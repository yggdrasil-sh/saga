// Saga - Seiten (Notizen im Notion-Stil) auf Basis von Editor.js
// Wird von notes.js erst beim Oeffnen des Notizen-Tabs nachgeladen.
// Alle Benutzerinhalte im Baum/Suche per textContent; Block-Inhalte bereinigt der Server.
(function () {
  'use strict';
  var HK = window.HK, $ = HK.$, el = HK.el, api = HK.api;

  // Editor.js markiert beim Link-Einfuegen die Auswahl mit execCommand('backColor') -> <span style="..."> -> CSP-Fehler
  // "Refused to apply inline style". Ersatz ohne Inline-Style: CSS Custom Highlight API (::highlight(hk-sel), style.css).
  (function () {
    var orig = document.execCommand;
    if (!orig || document.execCommand.hkPatched) return;
    document.execCommand = function (cmd, ui, val) {
      if (String(cmd).toLowerCase() !== 'backcolor') return orig.apply(document, arguments);
      try {
        if (window.CSS && CSS.highlights && window.Highlight) {
          var sel = window.getSelection();
          if (val && val !== 'transparent' && sel && sel.rangeCount) CSS.highlights.set('hk-sel', new window.Highlight(sel.getRangeAt(0).cloneRange()));
          else CSS.highlights.delete('hk-sel');
        }
      } catch (e) { /* nur Optik */ }
      return true;
    };
    document.execCommand.hkPatched = true;
  })();

  var I18N = { messages: {
    ui: {
      blockTunes: { toggler: { 'Click to tune': T('Optionen'), 'or drag to move': T('oder ziehen zum Verschieben') } },
      inlineToolbar: { converter: { 'Convert to': T('Umwandeln in') } },
      toolbar: { toolbox: { Add: T('Block hinzufügen') } },
      popover: { Filter: T('Filtern …'), 'Nothing found': T('Nichts gefunden'), 'Convert to': T('Umwandeln in') }
    },
    // Block-Menue filtert nur nach dem Namen -> "Aufzählungsliste" (wie Notion), damit "Liste" auch die Aufzaehlung findet
    toolNames: { Text: T('Text'), Heading: T('Überschrift'), 'Unordered List': T('Aufzählungsliste'), 'Ordered List': T('Nummerierte Liste'),
      Checklist: T('Checkliste'), Quote: T('Zitat'), Code: T('Code'), Delimiter: T('Trennlinie'), Bold: T('Fett'), Italic: T('Kursiv'),
      Link: T('Link'), Marker: T('Markieren'), InlineCode: T('Code'), 'Inline Code': T('Code'),
      Table: T('Tabelle'), Image: T('Bild'), Attachment: T('Datei'), Attaches: T('Datei') },
    tools: {
      link: { 'Add a link': T('Link einfügen') },
      header: { 'Heading 1': T('Überschrift 1'), 'Heading 2': T('Überschrift 2'), 'Heading 3': T('Überschrift 3'), 'Heading 4': T('Überschrift 4') },
      list: { Unordered: T('Aufzählung'), Ordered: T('Nummeriert'), Checklist: T('Checkliste'), 'Start with': T('Beginnt mit'), 'Counter type': T('Zählweise') },
      quote: { 'Align Left': T('Linksbündig'), 'Align Center': T('Zentriert') },
      table: { 'With headings': T('Mit Kopfzeile'), 'Without headings': T('Ohne Kopfzeile'), 'Add column to left': T('Spalte links einfügen'),
        'Add column to right': T('Spalte rechts einfügen'), 'Delete column': T('Spalte löschen'), 'Add row above': T('Zeile oberhalb einfügen'),
        'Add row below': T('Zeile unterhalb einfügen'), 'Delete row': T('Zeile löschen'), Stretch: T('Volle Breite') },
      image: { Caption: T('Bildunterschrift'), 'Select an Image': T('Bild auswählen'), 'With border': T('Mit Rahmen'),
        'Stretch image': T('Volle Breite'), 'With background': T('Mit Hintergrund') },
      attaches: { 'Select file to upload': T('Datei auswählen'), 'File title': T('Titel') }
    },
    blockTunes: {
      delete: { Delete: T('Löschen'), 'Click to delete': T('Zum Löschen erneut klicken') },
      moveUp: { 'Move up': T('Nach oben') }, moveDown: { 'Move down': T('Nach unten') }
    }
  } };

  // --- Editor.js nachladen ---------------------------------------------------
  var V = document.body.dataset.v || '';
  // 2.5 (Tiptap-Umbau T2): Seiten-Editor dieser Sitzung (Admin editor.engine / Konto-Wahl, saga.core.editor_engine)
  var TIPTAP = document.body.dataset.editor === 'tiptap';
  // 2.5 (P6-1): Inline-Leiste mit Farbe und Formel (static/editor25.js)
  var INLINE_TB = ['bold', 'italic', 'link', 'hkcolor', 'marker', 'inlineCode', 'hkmath', 'hkdate'];
  var VENDOR = ['editorjs.umd.js', 'header.umd.js', 'editorjs-list.umd.js', 'quote.umd.js',
                'code.umd.js', 'delimiter.umd.js', 'inline-code.umd.js', 'marker.umd.js',
                'table.umd.js', 'image.umd.js', 'attaches.umd.js', 'drag-drop.js'];
  // async=false: alle Skripte laden parallel, ausgefuehrt werden sie trotzdem in dieser Reihenfolge (Bughunt P04 -
  // vorher wurde jedes erst nach dem onload des vorigen eingefuegt: 12 Rundreisen nacheinander)
  function loadScript(src) {
    return new Promise(function (ok, fail) {
      var s = document.createElement('script'); s.async = false; s.src = src; s.onload = ok;
      s.onerror = function () { fail(new Error(T('Laden fehlgeschlagen: {src}', { src: src }))); };
      document.body.appendChild(s);
    });
  }
  var vendorReady = null;
  function loadVendor() {
    if (vendorReady) return vendorReady;
    // CSS als Datei (CSP-konform). Die ids sorgen dafuer, dass Editor.js selbst KEINE <style>-Tags injiziert.
    var l = document.createElement('link'); l.rel = 'stylesheet'; l.id = 'editor-js-styles';
    l.href = '/static/vendor/editorjs/editorjs.css?v=' + V; document.head.appendChild(l);
    var m = document.createElement('meta'); m.id = 'codex-tooltips-style'; document.head.appendChild(m);
    vendorReady = Promise.all(VENDOR.map(function (f) { return loadScript('/static/vendor/editorjs/' + f + '?v=' + V); }));
    return vendorReady;
  }

  // --- Markdown-Kuerzel beim Tippen (wie in Notion) --------------------------
  // "# ", "## ", "### ", "- ", "* ", "1. ", "[] ", "> ", "```", "---" am Anfang eines Absatzes
  var SHORTCUTS = [
    [/^#\s/, function (r) { return ['header', { text: r, level: 1 }]; }],
    [/^##\s/, function (r) { return ['header', { text: r, level: 2 }]; }],
    [/^###\s/, function (r) { return ['header', { text: r, level: 3 }]; }],
    [/^####\s/, function (r) { return ['header', { text: r, level: 4 }]; }],
    [/^[-*]\s/, function (r) { return ['list', { style: 'unordered', meta: {}, items: [{ content: r, meta: {}, items: [] }] }]; }],
    [/^1[.)]\s/, function (r) { return ['list', { style: 'ordered', meta: {}, items: [{ content: r, meta: {}, items: [] }] }]; }],
    [/^\[\s?\]\s/, function (r) { return ['list', { style: 'checklist', meta: {}, items: [{ content: r, meta: { checked: false }, items: [] }] }]; }],
    [/^>\s/, function (r) { return ['quote', { text: r, caption: '', alignment: 'left' }]; }],
    [/^```$/, function () { return ['code', { code: '' }]; }],
    [/^---$/, function () { return ['delimiter', {}]; }]
  ];
  function tryShortcut(editor) {
    var i = editor.blocks.getCurrentBlockIndex();
    var blk = i >= 0 && editor.blocks.getBlockByIndex(i);
    if (!blk || blk.name !== 'paragraph') return;
    var node = blk.holder.querySelector('.ce-paragraph');
    if (!node) return;
    var txt = node.textContent.replace(/\u00a0/g, ' ');
    for (var k = 0; k < SHORTCUTS.length; k++) {
      var m = txt.match(SHORTCUTS[k][0]);
      if (!m) continue;
      var rest = HK.escapeHtml(txt.slice(m[0].length));
      var res = SHORTCUTS[k][1](rest);
      editor.blocks.insert(res[0], res[1], undefined, i, true, true);   // Absatz ersetzen
      if (res[0] === 'delimiter') {                                      // nach Trennlinie weiterschreiben
        editor.blocks.insert('paragraph', { text: '' }, undefined, i + 1, true);
        editor.caret.setToBlock(i + 1, 'start');
      } else {
        editor.caret.setToBlock(i, 'end');
      }
      return;
    }
  }

  // --- Block-Menue ("/") ---------------------------------------------------------
  // Editor.js uebernimmt im gefilterten Menue mit Enter nur einen per Pfeiltaste markierten Eintrag; getippt + Enter
  // blieb wirkungslos und weiterer Text landete im Filter. Ohne Markierung -> erster sichtbarer Treffer.
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return;
    var t = e.target;
    if (!t || !t.classList || !t.classList.contains('cdx-search-field__input')) return;
    var pop = t.closest('.ce-popover');
    if (!pop || !pop.classList.contains('ce-popover--opened') || pop.querySelector('.ce-popover-item--focused')) return;
    if (slashColorPick(slashSrc || slashP, t.value)) { e.preventDefault(); e.stopPropagation(); return; }     // 2.5 (G3)
    // 2.4 (Testrunde W7): Editor.js filtert verzoegert - bei schnellem "/Hinweis⏎" ist noch nichts ausgeblendet. Daher
    // selbst nach dem Suchtext abgleichen (Titel beginnt mit / enthaelt ihn), erst sonst der erste sichtbare Eintrag.
    var first = slashMatch(pop, t.value) || [].filter.call(pop.querySelectorAll('.ce-popover-item'), function (x) {
      return !x.classList.contains('ce-popover-item--hidden') && !x.classList.contains('ce-popover-item--disabled') && x.getClientRects().length;
    })[0];
    if (!first) return;
    e.preventDefault(); e.stopPropagation();
    first.click();
  }, true);
  // Eintrag des Block-Menues zum Suchtext q: Titel beginnt mit q, sonst enthaelt ihn, sonst Werkzeugname; null = keiner
  function slashMatch(pop, q) {
    q = String(q || '').replace(/\u00a0/g, ' ').trim().toLowerCase();
    if (!q || !pop) return null;
    var all = [].filter.call(pop.querySelectorAll('.ce-popover-item'), function (x) { return !x.classList.contains('ce-popover-item--disabled'); });
    function ti(x) { var e = x.querySelector('.ce-popover-item__title'); return e ? e.textContent.trim().toLowerCase() : ''; }
    return all.filter(function (x) { return ti(x).indexOf(q) === 0; })[0] || all.filter(function (x) { return ti(x).indexOf(q) >= 0; })[0]
      || all.filter(function (x) { return String(x.getAttribute('data-item-name') || '').toLowerCase().indexOf(q) === 0; })[0]
      || (q.length >= 3 ? all.filter(function (x) { return slashKwOf(x).indexOf(q) >= 0; })[0] : null) || null;
  }
  // 2.5 (Unterseiten): weitere Suchbegriffe je Eintrag (toolbox.kw, z. B. "Galerie" -> Unterseiten). Editor.js filtert nur nach
  // dem Titel - Treffer ueber Suchbegriffe blendet slashKwShow nach dessen Filtern wieder ein.
  function slashKwOf(x) {
    var e = x.querySelector('.ce-popover-item__title'), t = e ? e.textContent.trim() : '';
    var tb = (typeof WidgetTool === 'function' && WidgetTool.toolbox) || [];
    for (var i = 0; i < tb.length; i++) if (tb[i].kw && tb[i].title === t) return tb[i].kw;
    return '';
  }
  function slashKwHit(x, q) { return q.length >= 3 && slashKwOf(x).indexOf(q) >= 0; }
  function slashKwShow(pop, q) {
    q = String(q || '').replace(/\u00a0/g, ' ').trim().toLowerCase();
    if (!pop || q.length < 3) return;
    var hit = false;
    [].forEach.call(pop.querySelectorAll('.ce-popover-item.ce-popover-item--hidden'), function (x) { if (slashKwHit(x, q)) { x.classList.remove('ce-popover-item--hidden'); hit = true; } });
    if (hit) [].forEach.call(pop.querySelectorAll('.ce-popover__nothing-found-message--displayed'), function (m) { m.classList.remove('ce-popover__nothing-found-message--displayed'); });
  }
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (!t || !t.classList || !t.classList.contains('cdx-search-field__input')) return;
    var pop = t.closest('.ce-popover'), q = t.value;
    setTimeout(function () { slashKwShow(pop, q); }, 0);       // nach dem Filtern von Editor.js (Ziel-Listener)
  }, true);                                                  // Capture: auch das nicht blubbernde input aus slashInline
  // Schnell getipptes "/Hinweis⏎" auf dem Desktop: der Text landete noch im Absatz (Menue war noch nicht offen bzw. hatte
  // das Suchfeld noch nicht) -> Enter waehlt den passenden Block, statt "/Hinweis" als Text stehen zu lassen.
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || mobilePop()) return;
    var t = e.target, p = t && t.closest ? t.closest('.ce-paragraph') : null;
    if (!p || !S.editor || !$('pg-editor').contains(p)) return;
    var cm = /^\/(.{2,40})$/.exec(slashText(p).trim());
    if (cm && (slashPopOpen() || p === slashSrc) && slashColor(cm[1])) {           // "/rot", "/rot hintergrund" (2.5, G3)
      e.preventDefault(); e.stopPropagation(); slashColorPick(p, cm[1]); return;
    }
    var m = /^\/([^\s\/]{1,40})$/.exec(slashText(p).trim()), pop = slashPopOpen();
    if (!m || (!pop && p !== slashSrc)) return;              // nur wenn das Menue offen ist bzw. "/" in einem leeren Absatz begann
    if (pop && pop.classList.contains('pg-slash-inline') && pop.querySelector('.ce-popover-item--focused')) return;   // per Pfeil gewaehlt: slashEnter
    var it = pop ? slashMatch(pop, m[1]) : null;
    if (pop && !it) return;                                  // kein passender Block: normales Enter (Text bleibt Text)
    e.preventDefault(); e.stopPropagation();
    if (it) { p.innerHTML = ''; slashReset(); slashSrc = null; it.click(); return; }
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(p) && (!best || best.holder.contains(x.holder))) best = x; });
    var ed = best ? best.ed : S.editor, q = m[1];
    try { ed.toolbar.toggleToolbox(true); } catch (err) { return; }
    (function pick(n) {                                      // Menue geht gleich auf: dann den passenden Block waehlen
      var pp = slashPopOpen(), x = slashMatch(pp, q);
      if (x) { p.innerHTML = ''; slashReset(); slashSrc = null; x.click(); return; }
      if (n > 0) { setTimeout(function () { pick(n - 1); }, 40); return; }
      try { ed.toolbar.close(); } catch (err) { /* egal */ }
    })(8);
  }, true);
  // Handy-Tastaturen melden beim Tastendruck oft key "Unidentified" -> Editor.js erkennt "/" nicht.
  // Ersatz: "/" allein in einem leeren Absatz (input-Ereignis) oeffnet das Block-Menue dieses Editors.
  document.addEventListener('input', function (e) {
    if (e.data !== '/' || !S.editor || document.querySelector('.ce-popover--opened')) return;
    var t = e.target, p = t && t.closest ? t.closest('.ce-paragraph') : null;
    if (!p || !$('pg-editor').contains(p) || p.textContent.replace(/\u00a0/g, ' ').trim() !== '/') return;
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(p) && (!best || best.holder.contains(x.holder))) best = x; });
    var ed = best ? best.ed : S.editor;
    slashReset(); slashP = p; slashSrc = p;      // Absatz war vor dem "/" leer -> darf beim Abbrechen geleert werden
    setTimeout(function () { try { ed.toolbar.toggleToolbox(true); } catch (err) { /* Editor noch nicht bereit */ } }, 0);
  }, true);
  // Handy (Editor.js unter 650 px): das Block-Menue ist ein Bottom-Sheet OHNE Suchfeld, Getipptes landet im Absatz.
  // Ersatz: solange das Menue offen ist und der Absatz mit "/" beginnt, filtert der Text dahinter die Eintraege;
  // Enter waehlt den ersten Treffer. Vor der Auswahl wird "/…" geleert, damit der Block ersetzt statt ergaenzt wird.
  var slashP = null;
  function mobilePop() {
    var pop = document.querySelector('.ce-popover--opened');
    if (pop && pop.classList.contains('pg-slash-inline')) return pop;          // Desktop: Filtern im Text (s. slashInline)
    if (!pop || pop.querySelector('.cdx-search-field') || !pop.querySelector('.ce-popover__overlay:not(.ce-popover__overlay--hidden)')) return null;
    return pop;
  }
  // Notion-Gefuehl (Desktop): Menue per "/" in einem leeren Absatz geoeffnet -> kein eigenes Suchfeld, der Cursor bleibt
  // im Text, Weitertippen filtert. Das (per CSS versteckte) Suchfeld von Editor.js bekommt den Text gespiegelt - so
  // filtert Editor.js selbst (Treffer, "Nichts gefunden", Pfeiltasten nur ueber Treffer).
  function slashInline(pop) {
    if (!pop || pop.classList.contains('pg-slash-inline') || !pop.classList.contains('ce-popover--opened') || !pop.closest('.ce-toolbox')) return;
    var p = slashSrc, si = pop.querySelector('.cdx-search-field__input');
    // schnell getippt ("/x"): Editor.js oeffnet das Menue erst nach dem naechsten Zeichen - das steht dann schon im Absatz
    var txt = slashText(p);
    if (!si || !p || !p.isConnected || !/^\/[^\s\/]{0,40}$/.test(txt.trim()) || !$('pg-editor').contains(p)) return;
    pop.classList.add('pg-slash-inline'); slashP = p;
    if (txt.trim().length > 1) { si.value = txt.trim().slice(1); si.dispatchEvent(new Event('input')); }
    p.focus();
    try { var r = document.createRange(); r.selectNodeContents(p); r.collapse(false); var sl = window.getSelection(); sl.removeAllRanges(); sl.addRange(r); } catch (err) { /* egal */ }
  }
  // Tasten im Absatz bei offenem Inline-Menue: Editor.js wuerde bei jeder Zeichentaste die Werkzeugleiste schliessen
  // (beforeKeydownProcessing) bzw. bei "/" ein zweites Menue oeffnen - Zeichen gehen nur in den Text
  document.addEventListener('keydown', function (e) {
    if (e.key.length !== 1 || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
    var pop = document.querySelector('.ce-popover--opened.pg-slash-inline');
    if (pop && slashP && slashP.contains(e.target)) e.stopImmediatePropagation();
  }, true);
  function slashText(p) { return p && p.isConnected ? p.textContent.replace(/\u00a0/g, ' ') : ''; }
  function slashReset() {
    [].forEach.call(document.querySelectorAll('.pg-slash-hidden'), function (x) { x.classList.remove('pg-slash-hidden'); });
    slashP = null;
  }
  function slashItems(pop) {
    return [].filter.call(pop.querySelectorAll('.ce-popover-item'), function (x) {
      return !x.classList.contains('pg-slash-hidden') && !x.classList.contains('ce-popover-item--hidden') && !x.classList.contains('ce-popover-item--disabled');
    });
  }
  function slashPick(pop) {
    var first = slashItems(pop).filter(function (x) { return x.classList.contains('ce-popover-item--focused'); })[0] || slashItems(pop)[0];
    if (!first) return false;
    if (slashText(slashP).charAt(0) === '/') slashP.innerHTML = '';
    slashReset(); first.click();
    return true;
  }
  document.addEventListener('input', function (e) {
    var pop = mobilePop(), t = e.target, p = t && t.closest ? t.closest('.ce-paragraph') : null;
    if (!pop || !p) return;
    var txt = slashText(p);
    if (pop.classList.contains('pg-slash-inline')) {
      if (p !== slashP) return;
      if (txt.charAt(0) !== '/') {                     // "/" wieder geloescht: Menue zu, Text bleibt wie getippt
        slashReset(); slashSrc = null;
        try { blockEd(p).toolbar.close(); } catch (err) { /* schon zu */ }
        return;
      }
      var si = pop.querySelector('.cdx-search-field__input');
      if (si) { si.value = txt.slice(1).replace(/^\s+/, ''); si.dispatchEvent(new Event('input')); }
      return;
    }
    if (txt.charAt(0) !== '/') return;
    slashP = p;
    var q = txt.slice(1).trim().toLowerCase();
    [].forEach.call(pop.querySelectorAll('.ce-popover-item'), function (x) {
      var ti = x.querySelector('.ce-popover-item__title');
      x.classList.toggle('pg-slash-hidden', !!q && !(ti && ti.textContent.toLowerCase().indexOf(q) >= 0) && !slashKwHit(x, q));
    });
  }, true);
  // Farbe per Slash-Kuerzel: "/…" entfernen, Menue schliessen, Block (den Absatz mit dem "/") einfaerben
  function slashColorPick(p, q) {
    var st = slashColor(q);
    if (!st || !p || !p.isConnected) return false;
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(p) && (!best || best.holder.contains(x.holder))) best = x; });
    var ed = best ? best.ed : S.editor;
    if (slashText(p).charAt(0) === '/') p.innerHTML = '';
    slashReset(); slashSrc = null;
    try { ed.toolbar.close(); } catch (err) { /* schon zu */ }
    if (!styleAt(p, st)) return true;
    HK.toast(T('Farbe: {farbe}', { farbe: st.bg ? T('{farbe} (Hintergrund)', { farbe: COLOR_NAMES[st.c] }) : COLOR_NAMES[st.c] }));
    setTimeout(function () { if (p.isConnected) { p.focus(); } }, 0);
    return true;
  }
  function slashEnter(e) {
    var pop = mobilePop();
    if (pop && slashP && slashP.contains(e.target) && slashText(slashP).charAt(0) === '/' && slashColorPick(slashP, slashText(slashP).slice(1))) {
      e.preventDefault(); e.stopPropagation(); return;
    }
    if (!pop || !slashP || slashText(slashP).charAt(0) !== '/' || !slashP.contains(e.target)) return;
    if (slashPick(pop)) { e.preventDefault(); e.stopPropagation(); }
  }
  document.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.isComposing && !e.shiftKey) slashEnter(e); }, true);
  document.addEventListener('beforeinput', function (e) { if (e.inputType === 'insertParagraph' || e.inputType === 'insertLineBreak') slashEnter(e); }, true);
  // Auswahl per Antippen: "/…" vorher leeren; Menue ueber "+" oder Overlay geschlossen -> Filter zuruecksetzen
  document.addEventListener('pointerdown', function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    var item = t.closest('.ce-popover-item'), pop = mobilePop();
    if (item && pop && pop.contains(item) && slashP && slashText(slashP).charAt(0) === '/' && slashText(slashP).length > 1) slashP.innerHTML = '';
    else if (t.closest('.ce-popover__overlay') && slashPopOpen()) slashUndo();      // Menue ohne Auswahl zu: "/…" weg
    else if (t.closest('.ce-toolbar__plus') || t.closest('.ce-popover__overlay')) slashReset();
  }, true);
  document.addEventListener('click', function (e) {
    var t = e.target;
    if (t && t.closest && t.closest('.ce-popover-item') && document.querySelector('.pg-slash-hidden')) setTimeout(slashReset, 0);
  }, true);
  // Menue ohne Auswahl geschlossen (Escape, auf dem Handy Tipp neben das Menue): "/" und den getippten Filter wieder
  // entfernen, sonst bleibt "/…" als Text stehen. Editor.js oeffnet das Menue per "/" nur in einem leeren Absatz -
  // dessen Inhalt war also nur "/…".
  var slashSrc = null;
  document.addEventListener('keydown', function (e) {
    if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target, p = t && t.closest ? t.closest('.ce-paragraph') : null;
    if (t && t.closest && t.closest('.ce-popover')) return;        // "/" im Suchfeld des Menues: Herkunft behalten
    slashSrc = p && $('pg-editor').contains(p) && !slashText(p).trim() ? p : null;
    if (slashSrc) setTimeout(function () { if (!slashPopOpen()) slashSrc = null; }, 150);   // Menue ging nicht auf -> normaler Text
  }, true);
  function slashUndo() {
    // Nur den Absatz leeren, in dem das Menue per "/" in einem LEEREN Absatz aufging (slashSrc). slashP allein reicht
    // nicht: der Handy-Filter setzt es fuer jeden Absatz, der mit "/" beginnt (z. B. "/usr/bin …") -> echter Text.
    var p = slashSrc, txt = slashText(p);
    // Handy: Filter steht im Absatz ("/…"); Desktop: Filter im Suchfeld des Menues, im Absatz nur "/"
    var mine = p && p === slashP ? txt.charAt(0) === '/' : txt.trim() === '/';
    // Inline-Menue (Desktop): der Filter steht sichtbar im Text - mit Leerzeichen ist das ein Satz ("/x y z"), kein Befehl:
    // Esc schliesst dann nur und laesst den Text stehen
    var ip = document.querySelector('.ce-popover--opened.pg-slash-inline');
    if (ip && p === slashP && /\s/.test(txt.trim())) mine = false;
    slashReset(); slashSrc = null;
    if (!p || !p.isConnected || !mine) return;
    p.innerHTML = '';
    setTimeout(function () {                    // nach dem Schliessen: Cursor zurueck in den (jetzt leeren) Absatz
      if (!p.isConnected) return;
      p.focus();
      try { var r = document.createRange(); r.setStart(p, 0); r.collapse(true); var s = window.getSelection(); s.removeAllRanges(); s.addRange(r); } catch (err) { /* egal */ }
    }, 0);
  }
  function slashPopOpen() {
    var pop = document.querySelector('.ce-popover--opened');
    return pop && !pop.closest('.ce-settings') && !pop.closest('.ce-inline-toolbar') ? pop : null;
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && slashPopOpen() && (slashP || slashSrc)) slashUndo();
  }, true);
  // Menue (Bloecke "/" und Block-Einstellungen) ganz im Fenster: Editor.js richtet es an der Plus-/Ziehgriff-Leiste
  // LINKS neben dem Inhalt aus - bei schmalem Rand (Fenster ~650-800 px, Spalten) lag es links ausserhalb ("…nts gefunden")
  function fitPop(pop) {
    var c = pop && pop.querySelector(':scope > .ce-popover__container');
    if (!c) return;
    c.style.marginLeft = '';
    if (!pop.classList.contains('ce-popover--opened')) {               // Element wird wiederverwendet; nur bei Bedarf aendern
      if (pop.classList.contains('pg-slash-inline')) pop.classList.remove('pg-slash-inline');   // (sonst Mutation -> Schleife)
      return;
    }
    if (getComputedStyle(c).position === 'fixed') return;                                                   // Handy: Bottom-Sheet
    slashInline(pop);
    var op = c.offsetParent; if (!op) return;
    // Block-Menue unter der Zeile statt darueber (verdeckt sonst den Text): Editor.js misst den Platz nur bis zum Ende
    // des Editors - am letzten Block ging es daher immer nach oben, obwohl im Fenster Platz war
    if (pop.closest('.ce-toolbox')) {
      var opr = op.getBoundingClientRect(), below = opr.bottom + 8 + c.offsetHeight, top = pop.classList.contains('ce-popover--open-top');
      if (top && below <= window.innerHeight - 8) pop.classList.remove('ce-popover--open-top');
      // umgekehrt (3308): Editor.js klappt nur nach oben, wenn der EDITOR unten endet - ragt das Menue unten aus dem
      // Fenster und ist oben Platz, nach oben klappen
      else if (!top && below > window.innerHeight - 8 && opr.top - 8 - c.offsetHeight >= 8) pop.classList.add('ce-popover--open-top');
    }
    // Lage ohne die Einblend-Animation (transform: scale) messen: Bezugsrahmen + offsetLeft
    var left = op.getBoundingClientRect().left + op.clientLeft + c.offsetLeft, right = left + c.offsetWidth;
    var vw = document.documentElement.clientWidth, pad = 8, dx = 0;
    if (pop.classList.contains('pg-slash-inline') && slashP && slashP.isConnected) {       // am Textanfang ausrichten
      dx = Math.round(slashP.getBoundingClientRect().left - left); left += dx; right += dx;
    }
    if (left < pad) dx += pad - left;
    else if (right > vw - pad) dx += Math.max(pad - left, vw - pad - right);
    if (dx) c.style.marginLeft = Math.round(dx) + 'px';
  }
  if (window.MutationObserver && $('pg-editor')) new MutationObserver(function (ms) {
    ms.forEach(function (m) {
      var t = m.target;
      if (t.classList && t.classList.contains('ce-popover') && !t.classList.contains('ce-popover--nested') && !t.classList.contains('ce-popover--inline')) fitPop(t);
    });
  }).observe($('pg-editor'), { attributes: true, attributeFilter: ['class'], subtree: true });

  // Enter, das Editor.js NICHT selbst behandelt hat (kein aktueller Block nach dem Umwandeln per "/" oder Kuerzel, Menue-
  // Zustand haengt, Handy-Tastatur mit keyCode 229): der Browser fuegte ein <div> IN die Ueberschrift/den Absatz ein, der
  // Sanitizer verwirft es beim Speichern -> Zeilen kleben zusammen ("KuchenMehl"). Editor.js verhindert bei eigenem Enter
  // schon das keydown, dann kommt kein beforeinput - hier also nur der Fall ohne Behandlung: Block an der Schreibmarke
  // teilen, Rest als neuen Absatz darunter (wie Editor.js selbst). BUG-011
  document.addEventListener('beforeinput', function (e) {
    if (e.defaultPrevented || e.inputType !== 'insertParagraph' || e.isComposing) return;
    var t = e.target, node = t && t.closest ? t.closest('.ce-paragraph, .ce-header') : null, box = $('pg-editor');
    var blk = node && node.parentNode && node.parentNode.classList.contains('ce-block__content') ? node.closest('.ce-block') : null;
    if (!blk || !box || !box.contains(node) || !node.isContentEditable) return;
    var sel = window.getSelection(), r = sel && sel.rangeCount ? sel.getRangeAt(0) : null;
    if (!r || !node.contains(r.startContainer) || !node.contains(r.endContainer)) return;
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(blk) && (!best || best.holder.contains(x.holder))) best = x; });
    var ed = best ? best.ed : S.editor, idx = [].filter.call(blk.parentNode.children, function (x) { return x.classList.contains('ce-block'); }).indexOf(blk);
    if (!ed || idx < 0) return;
    e.preventDefault();
    r.deleteContents();
    var tail = document.createRange(); tail.setStart(r.endContainer, r.endOffset); tail.setEnd(node, node.childNodes.length);
    var tmp = document.createElement('div'); tmp.appendChild(tail.extractContents());
    var rest = tmp.textContent.trim() ? tmp.innerHTML : '';          // trim() kennt auch das geschuetzte Leerzeichen
    try { ed.toolbar.close(); } catch (err) { /* Komfort */ }
    ed.blocks.insert('paragraph', { text: rest }, undefined, idx + 1, true);
    ed.caret.setToBlock(idx + 1, 'start');
  });

  // 2.4 (Testrunde W7): Aus einem Zitat (Editor.js-Quote: Enter = Zeilenumbruch) per Tastatur herauskommen: Enter in
  // einer leeren letzten Zeile oder in "Quelle", bzw. Pfeil nach unten am Ende -> neuer Absatz darunter (wie Notion).
  function blockEd(blk) {
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(blk) && (!best || best.holder.contains(x.holder))) best = x; });
    return best ? best.ed : S.editor;
  }
  function caretAtEnd(node) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || !sel.isCollapsed) return false;
    var r = sel.getRangeAt(0), tail = document.createRange();
    tail.setStart(r.endContainer, r.endOffset); tail.setEnd(node, node.childNodes.length);
    return !tail.toString().replace(/[\u00a0\n\s]/g, '').length;
  }
  function leaveBlock(blk, trim) {
    var ed = blockEd(blk), idx = [].filter.call(blk.parentNode.children, function (x) { return x.classList.contains('ce-block'); }).indexOf(blk);
    if (!ed || idx < 0) return false;
    if (trim) {                                          // leere letzte Zeile(n) entfernen
      var last;
      while ((last = trim.lastChild) && ((last.nodeName === 'BR') || (last.nodeType === 3 && !last.textContent.replace(/[\u00a0\s]/g, '').length)
             || (last.nodeName === 'DIV' && !last.textContent.replace(/[\u00a0\s]/g, '').length))) trim.removeChild(last);
    }
    var next = ed.blocks.getBlockByIndex(idx + 1);
    if (next && next.name === 'paragraph' && next.holder && !next.holder.textContent.trim()) { ed.caret.setToBlock(idx + 1, 'start'); return true; }
    try { ed.toolbar.close(); } catch (err) { /* Komfort */ }
    ed.blocks.insert('paragraph', {}, undefined, idx + 1, true);
    ed.caret.setToBlock(idx + 1, 'start');
    S.dirtyBody = true; schedule();
    return true;
  }
  document.addEventListener('keydown', function (e) {
    if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey || (e.key !== 'Enter' && e.key !== 'ArrowDown')) return;
    var t = e.target, q = t && t.closest ? t.closest('.cdx-quote') : null;
    if (!q || !$('pg-editor') || !$('pg-editor').contains(q) || readOnly()) return;
    var blk = q.closest('.ce-block'), txt = q.querySelector('.cdx-quote__text'), cap = q.querySelector('.cdx-quote__caption');
    if (!blk) return;
    var inCap = cap && cap.contains(t), field = inCap ? cap : txt;
    if (!field || !caretAtEnd(field)) return;
    if (e.key === 'Enter') {
      if (e.shiftKey) return;
      if (inCap) { e.preventDefault(); e.stopPropagation(); leaveBlock(blk); return; }
      var html = txt.innerHTML, plain = txt.innerText || '';
      // zweites Enter: letzte Zeile ist leer (Editor.js-Quote fuegt <br> bzw. <div><br></div> ein)
      if (/(<br\s*\/?>\s*|<div[^>]*>(<br\s*\/?>)?<\/div>\s*)$/i.test(html) && /\n\s*$/.test(plain)) {
        e.preventDefault(); e.stopPropagation(); leaveBlock(blk, txt);
      }
      return;
    }
    if (inCap || !cap || !cap.textContent.trim()) {        // Pfeil nach unten am Ende: unter das Zitat
      var b = blockEd(blk), idx = [].filter.call(blk.parentNode.children, function (x) { return x.classList.contains('ce-block'); }).indexOf(blk);
      if (b && idx === b.blocks.getBlocksCount() - 1) { e.preventDefault(); e.stopPropagation(); leaveBlock(blk); }
    }
  }, true);

  // --- Zustand ---------------------------------------------------------------
  var S = { pages: [], shared: [], cur: null, editor: null, loading: false, dirtyBody: false, dirtyTitle: false, timer: null,
            open: {}, onCount: function () {} };
  try { S.open = JSON.parse(HK.store('hk-pg-open') || '{}') || {}; } catch (e) { S.open = {}; }
  function saveOpen() { HK.store('hk-pg-open', JSON.stringify(S.open)); }
  // Eigene Seiten (S.pages) und fuer mich freigegebene fremde Seiten (S.shared, /api/shared)
  // Index ueber S.pages/S.shared (ID -> Seite, Elternseite -> Kinder): statt Array.find je Seite (O(n^2) beim Baum).
  // Wird neu gebaut, sobald S.pages/S.shared ersetzt werden oder ihre Laenge sich aendert; wer parent_id einer
  // Seite direkt aendert, ruft dropIdx(). Reihenfolge der Kinder = Reihenfolge in S.pages (wie vorher filter()).
  var IX = null;
  function dropIdx() { IX = null; }
  function pix() {
    if (IX && IX.p === S.pages && IX.s === S.shared && IX.np === S.pages.length && IX.ns === S.shared.length) return IX;
    var ix = { p: S.pages, s: S.shared, np: S.pages.length, ns: S.shared.length, own: new Map(), sh: new Map(),
               kids: new Map(), top: [], shKids: new Map() };
    S.pages.forEach(function (p) { if (!ix.own.has(p.id)) ix.own.set(p.id, p); });
    S.shared.forEach(function (p) {
      if (!ix.sh.has(p.id)) ix.sh.set(p.id, p);
      if (!p.root) { var l = ix.shKids.get(p.parent_id); if (!l) ix.shKids.set(p.parent_id, l = []); l.push(p); }
    });
    S.pages.forEach(function (p) {
      var k = p.parent_id || null, l = ix.kids.get(k); if (!l) ix.kids.set(k, l = []); l.push(p);
      if (k !== null && !ix.own.has(k) && !ix.sh.has(k)) ix.top.push(p);            // Elternseite unbekannt: oben anzeigen
      else if (k === null) ix.top.push(p);
    });
    return (IX = ix);
  }
  function byId(id) { var ix = pix(); return ix.own.get(id) || ix.sh.get(id) || null; }
  function allPages() { return S.pages.concat(S.shared); }
  // Rolle auf der offenen Seite: owner > edit > comment > view (fehlt das Feld: aeltere Antwort = eigene Seite)
  function role() { return S.cur ? (S.cur.role || 'owner') : null; }
  // Seite einer anderen Saga-Instanz (Foederation): negative ID, Inhalt kommt ueber den eigenen Server
  // Schlagworte defensiv: Daten anderer Instanzen koennen kaputt sein (BUG-034)
  function tagsOf(p) { return p && Array.isArray(p.tags) ? p.tags.filter(function (t) { return typeof t === 'string'; }) : []; }
  function remoteId(id) { return typeof id === 'number' && id < 0; }
  // 2.3: was mit dem Server einer fremden Seite geht (db subpages upload versions export presence live chatgroups);
  // eigene Seiten koennen alles. Aeltere Gegenstellen (2.1/2.2) melden nichts - dann wie bisher nur Lesen/Bearbeiten/Kommentare.
  function remCap(p, cap) { return !p || !remoteId(p.id) || ((p.remote || {}).caps || []).indexOf(cap) >= 0; }
  function isOwner() { return role() === 'owner'; }
  function foreign() { return !!S.cur && !isOwner(); }
  function canEdit() { var r = role(); return r === 'owner' || r === 'edit'; }
  function roRole() { return !!S.cur && !canEdit(); }                    // Lesen/Kommentieren: Editor schreibgeschuetzt
  function readOnly() { return !!S.cur && (!!S.cur.locked || roRole()); }
  // Rollen-Etiketten (eigene Schluessel mit ##Rolle: im Englischen "Can edit" statt der Aktion "Edit")
  var ROLE_NAME = { owner: T('Eigentümer'), edit: T('Bearbeiten##Rolle'), comment: T('Kommentieren##Rolle'), view: T('Lesen##Rolle') };
  var ROLE_YOU = { edit: T('Du kannst bearbeiten'), comment: T('Du kannst lesen und kommentieren'), view: T('Du kannst lesen') };
  var ROLE_HELP = { view: T('Lesen: Seite, Unterseiten und Einträge ansehen und exportieren.'),
                    comment: T('Kommentieren: lesen und Kommentare schreiben.'),
                    edit: T('Bearbeiten: Inhalte ändern und Unterseiten anlegen. Löschen, Verschieben und Teilen bleibt bei dir.') };
  var RANK = { view: 1, comment: 2, edit: 3, owner: 4 };
  // Gruppen-/Personen-Symbol einfarbig (CSS-Maske in Textfarbe) statt des farbigen Emojis
  function grpIc(cls) { var s = el('span', 'ic-grp' + (cls ? ' ' + cls : '')); s.setAttribute('aria-hidden', 'true'); return s; }
  // Uploads in fremde Seiten: Datei gehoert dem Eigentuemer (Server prueft 'edit') - Editor.js liest die Kopfzeilen beim Hochladen
  var UPH = { 'X-Saga': '1' };
  function uploadNote() { if (foreign()) UPH['X-Saga-Note'] = String(S.cur.id); else delete UPH['X-Saga-Note']; HK.fileNote = foreign() ? S.cur.id : null; }
  function children(pid) { var ix = pix(); return (pid === null ? ix.top : ix.kids.get(pid) || []).slice(); }
  function ancestors(id) { var out = [], p = byId(id), guard = 0; while (p && p.parent_id && guard++ < 50) { p = byId(p.parent_id); if (p) out.unshift(p); } return out; }
  function descendants(id) {
    var out = [], st = [id], ix = pix();
    while (st.length) {
      var x = st.pop();
      (x === null ? S.pages.filter(function (p) { return p.parent_id === null; }) : ix.kids.get(x) || []).forEach(function (p) { out.push(p.id); st.push(p.id); });
    }
    return out;
  }
  function label(p) { return p && p.title ? p.title : T('Unbenannt'); }
  function nSub(n) { return n === 1 ? T('1 Unterseite') : T('{n} Unterseiten', { n: n }); }

  // Speicherstatus. Notion-Gefuehl (Design-Studie U4): Routine ("Ungespeichert …", "Speichert …", "Gespeichert ✓") bleibt
  // still (cls 'quiet': unsichtbar, beim Ueberfahren der Kopfzeile dezent lesbar); sichtbar nur Fehler, Konflikt, offline
  // und fremde Aenderungen
  function state(t, cls) {
    if (t && / quiet/.test(' ' + (cls || '')) && navigator.onLine === false) { t = T('Offline – Änderungen werden gespeichert, sobald die Verbindung wieder da ist'); cls = 'warn'; }
    var s = $('pg-state'); s.textContent = t; s.title = t; s.className = 'note-state ' + (cls || '');
  }
  // offline: sagen, dass (noch) nicht gespeichert wird; wieder online -> liegengebliebenes speichern
  window.addEventListener('offline', function () { if (S.cur && !readOnly() && !S.conflict && !S.lost) state(T('Offline – Änderungen werden gespeichert, sobald die Verbindung wieder da ist'), 'warn'); });
  window.addEventListener('online', function () {
    if (!S.cur || readOnly() || S.conflict || S.lost) return;        // Konflikt/Zugriff weg: deren Meldung bleibt stehen
    if (S.dirtyBody || S.dirtyTitle) schedule(); else if (/\bwarn\b/.test($('pg-state').className)) state('', 'quiet');
  });

  // --- Seitenbaum -----------------------------------------------------------
  function renderTree() {
    var ul = $('pg-tree');
    HK.treeNav.keep(ul, function () {                      // Fokus bleibt auf derselben Seite (A11Y-11)
      ul.textContent = ''; treeRootDnd(ul);
      treeNodes(ul, children(null), 0, children, true);
      if (!S.pages.length) {                               // statt leerer Liste
        var nl = el('li', 'pg-tree-empty', T('Noch keine Seiten')); nl.setAttribute('role', 'treeitem'); nl.setAttribute('aria-disabled', 'true'); ul.appendChild(nl);
      }
    });
    renderShared();
    $('pg-empty').hidden = S.pages.length > 0 || S.shared.length > 0 || !!S.cur || !!($('pg-noaccess') && !$('pg-noaccess').hidden);
    pickHintSoon();
    S.onCount(S.pages.length);
    renderFavs();
  }
  // Seiten vorhanden (eigene oder geteilte), aber keine offen - z. B. nur geteilte Seiten sind eingetroffen oder die offene
  // Seite liegt jetzt im Papierkorb: Hinweis statt leerer Flaeche (BUG-095). Kurz verzoegert, sonst blitzt er beim Oeffnen auf.
  var pickT = null;
  function pickHintSoon() { clearTimeout(pickT); pickT = setTimeout(pickHint, 400); }
  function pickHint() {
    var h = $('pg-pick');
    if (!h) {
      h = el('div', 'pages-empty pg-pick'); h.id = 'pg-pick'; h.setAttribute('role', 'status');
      h.appendChild(el('p', null, T('Wähle links eine Seite – oder lege eine neue an.')));
      var b = el('button', 'btn', T('+ Neue Seite')); b.type = 'button';
      b.addEventListener('click', function () { newPageMenu(b, null); }); h.appendChild(b);
      $('pg-empty').parentNode.insertBefore(h, $('pg-empty'));
    }
    var busy = function (id) { var x = $(id); return !!x && !x.hidden; };
    h.hidden = !!S.cur || !(S.pages.length || S.shared.length) || busy('page') || busy('pg-empty') || busy('pg-noaccess') || busy('pg-trash') || EMBED;
  }
  // Ein Zweig des Baums - eigene Seiten (mit Ziehen) und "Mit mir geteilt" (ohne Ziehen, "+" nur mit 'Bearbeiten')
  // A11Y-11: echter Baum (static/treenav.js) - die Zeile (li) ist der EINE Fokus-Punkt, Twisty und "+" sind keine Tab-Stopps;
  // Name = nur der Seitenname, "Geteilt"/"Vorlage"/neue Kommentare als Beschreibung
  function treeNodes(list, items, depth, kidsOf, own) {
    items.forEach(function (p, i) {
      // Datenbank-Zeilen erscheinen nicht einzeln im Baum (wie in Notion)
      var kids = p.kind === 'database' ? [] : kidsOf(p.id), li = el('li', 'pg-node');
      var desc = [];
      if (p.template) desc.push(T('Vorlage'));
      if (own && p.shared) desc.push(T('Geteilt'));
      if (!own && p.root && p.owner) desc.push(T('Geteilt von {name} · {role}', { name: p.owner.name, role: ROLE_YOU[p.role] || '' }));
      if (p.unread) desc.push(T('Neue Kommentare'));
      HK.treeNav.item(li, { id: p.id, level: depth + 1, pos: i + 1, size: items.length, expanded: kids.length ? !!S.open[p.id] : null,
                            current: !!(S.cur && S.cur.id === p.id), name: label(p), desc: desc.join(', ') });
      var row = el('div', 'pg-row' + (S.cur && S.cur.id === p.id ? ' on' : ''));
      row.style.paddingLeft = (0.35 + depth * 1.05) + 'rem';
      var tw = el('button', 'pg-twisty' + (kids.length ? '' : ' leaf'), kids.length ? '▸' : '');
      tw.type = 'button'; tw.tabIndex = -1;
      if (S.open[p.id]) tw.classList.add('open');
      if (kids.length) tw.setAttribute('aria-label', S.open[p.id] ? T('Zuklappen') : T('Aufklappen'));
      else tw.setAttribute('aria-hidden', 'true');
      // Auf-/Zuklappen: nur diesen Ast neu aufbauen bzw. entfernen (nicht den ganzen Baum)
      tw.addEventListener('click', function (e) {
        e.stopPropagation(); if (!kids.length) return;
        S.open[p.id] = !S.open[p.id]; saveOpen();
        var now = p.kind === 'database' ? [] : kidsOf(p.id), old = li.querySelector(':scope > .pg-sub');
        if (old) li.removeChild(old);
        tw.classList.toggle('open', !!S.open[p.id]);
        tw.setAttribute('aria-label', S.open[p.id] ? T('Zuklappen') : T('Aufklappen'));
        li.setAttribute('aria-expanded', S.open[p.id] ? 'true' : 'false');
        if (now.length && S.open[p.id]) { var s2 = el('ul', 'pg-sub'); s2.setAttribute('role', 'group'); treeNodes(s2, now, depth + 1, kidsOf, own); li.appendChild(s2); }
      });
      var go = el('div', 'pg-go'); go.setAttribute('data-tn-go', '');
      var ic = icoNode(p.icon, '📄', 'pg-ic'); ic.setAttribute('aria-hidden', 'true'); go.appendChild(ic);
      go.appendChild(el('span', 'pg-name', label(p)));
      if (p.template) go.appendChild(el('span', 'pg-badge', T('Vorlage')));
      if (p.unread) { var ud = el('span', 'pg-unread'); ud.title = T('Neue Kommentare'); go.appendChild(ud); }
      if (own && p.shared) {
        var si = el('span', 'pg-shared-ic'); si.appendChild(grpIc()); si.title = T('Geteilt'); go.appendChild(si);
      }
      if (!own && p.root && p.owner) go.title = T('Geteilt von {name} · {role}', { name: p.owner.name, role: ROLE_YOU[p.role] || '' });
      go.addEventListener('click', function () { openPage(p.id); });
      row.appendChild(tw); row.appendChild(go);
      if (own || (p.role === 'edit' && remCap(p, 'subpages'))) {      // fremde Instanz: nur, wenn ihr Server es kann (2.3)
        var plus = el('button', 'pg-add', '+'); plus.type = 'button'; plus.title = T('Unterseite hinzufügen'); plus.tabIndex = -1;
        plus.setAttribute('aria-label', T('Unterseite zu {name} hinzufügen', { name: label(p) }));
        plus.addEventListener('click', function (e) { e.stopPropagation(); if (own) newPageMenu(plus, p.id); else sharedPlusMenu(plus, p); });
        row.appendChild(plus);
      }
      li.appendChild(row);
      if (own) treeDnd(row, p);
      if (kids.length && S.open[p.id]) { var sub = el('ul', 'pg-sub'); sub.setAttribute('role', 'group'); treeNodes(sub, kids, depth + 1, kidsOf, own); li.appendChild(sub); }
      list.appendChild(li);
    });
  }
  function sharedKids(pid) { return (pix().shKids.get(pid) || []).slice(); }
  // "Mit mir geteilt": oberste geteilte Seiten (mit Eigentuemer im Tooltip und klein darunter), aufklappbar
  function renderShared() {
    var box = $('pg-shared-box'), ul = $('pg-shared-tree'); if (!box || !ul) return;
    var roots = S.shared.filter(function (p) { return p.root; });
    box.hidden = !roots.length && !S.shareOff; ul.textContent = '';
    var n = S.shared.filter(function (p) { return p.unread; }).length, cnt = $('pg-shared-n');
    if (cnt) {                                             // Zahl am Bereich: Seiten mit neuen Kommentaren
      cnt.hidden = !n; cnt.textContent = n ? String(n) : '';
      cnt.title = n === 1 ? T('1 Seite mit neuen Kommentaren') : T('{n} Seiten mit neuen Kommentaren', { n: n });
    }
    var off = $('pg-shared-off'); if (off) off.hidden = !S.shareOff;
    HK.treeNav.keep(ul, function () {
      treeNodes(ul, roots, 0, sharedKids, false);
      [].forEach.call(ul.children, function (li, i) {      // Eigentuemer klein unter der obersten Seite
        var p = roots[i], go = li.querySelector('.pg-go');
        if (p && p.owner && go) { var o = el('span', 'pg-owner', p.owner.name); go.querySelector('.pg-name').appendChild(o); }
      });
    });
  }

  function renderCrumbs() {
    var c = $('pg-crumbs'); c.textContent = '';
    if (!S.cur) return;
    ancestors(S.cur.id).forEach(function (a) {
      var b = el('button', 'crumb', (ti(a.icon) ? ti(a.icon) + ' ' : '') + label(a)); b.type = 'button';
      b.addEventListener('click', function () { openPage(a.id); });
      c.appendChild(b); c.appendChild(el('span', 'crumb-sep', '/'));
    });
    c.appendChild(el('span', 'crumb cur', (ti(S.cur.icon) ? ti(S.cur.icon) + ' ' : '') + label(S.cur)));
  }

  // Seitenbaum neu laden. Mehrere Aufrufe, waehrend eine Anfrage laeuft, teilen sich EINE weitere Anfrage, die erst danach
  // startet - jeder Aufrufer bekommt also Daten, die nach seinem Aufruf geholt wurden (nichts veraltet), aber 5 Aktionen
  // kurz hintereinander kosten 2 statt 5 vollstaendige Baum-Abfragen.
  var LL = null, LLnext = null;
  function loadList() {
    if (LLnext) return LLnext;
    if (LL) return (LLnext = LL.catch(function () {}).then(function () { LLnext = null; return startList(); }));
    return startList();
  }
  function startList() {
    var p = LL = loadListNow();
    var done = function () { if (LL === p) LL = null; };
    p.then(done, done);
    return p;
  }
  // Neuer Datenbank-Eintrag (eigene Datenbank): lokal in S.pages/S.all eintragen statt den ganzen Baum neu zu laden.
  // Eintraege erscheinen nicht im Baum; gebraucht werden sie fuer byId (Pfad, Seitenkopf), Relationen und Suche. Gleiche
  // Felder wie /api/notes; der naechste vollstaendige Abgleich (Aktion, Live-Kanal, Rueckkehr in den Tab) ersetzt den Eintrag.
  // false: Datenbank gehoert jemand anderem -> der Aufrufer laedt wie bisher neu (S.shared braucht Rolle/Eigentuemer).
  function addRowLocal(dbId, d, title) {
    var db = pix().own.get(dbId);
    if (LL || !db || db.kind !== 'database' || !d || !d.id || byId(d.id)) return false;   // LL: laufender Abgleich kaeme ohne ihn zurueck
    var p = { id: d.id, title: title || '', icon: '', parent_id: dbId, updated: d.updated, tags: [], pinned: false, template: false,
              kind: 'page', archived: false, locked: false, shared: false, unread: false };
    if (S.all && S.all !== S.pages) S.all.push(p);
    S.pages.push(p);
    renderTree(); renderCrumbs(); renderTagBar(); renderFiltered();      // wie nach loadList (Zaehler, Leer-Hinweise)
    return true;
  }
  // Seitenbaum per Abgleich (2.2, docs/APP-API-LIVE.md "Seitenbaum abgleichen"): beim ersten Mal ganz (delta=1, mit Stand),
  // danach nur Geaendertes seit dem Stand (since=...) - eingearbeitet in eine NEUE Liste in derselben Reihenfolge wie ein
  // ganzes /api/notes (jede geaenderte Seite steht hinter ihrem "after"; unveraenderte Eintraege bleiben dieselben
  // Objekte). Der Server antwortet mit full:true, wenn der Stand nicht mehr passt; spaetestens alle 30 min holt das Web
  // trotzdem einmal alles.
  var TREE_FULL_MS = 30 * 60 * 1000;
  function fetchTree() {
    var cur = S.treeCur, base = S.all;
    var full = !cur || !base || Date.now() - (S.treeFullAt || 0) > TREE_FULL_MS;
    return api('GET', full ? '/api/notes?delta=1' : '/api/notes?since=' + encodeURIComponent(cur)).then(function (d) {
      if (Array.isArray(d)) { S.treeCur = null; return d; }                       // Server ohne Abgleich: ganze Liste
      S.treeCur = d.cursor || null;
      if (d.full || full) { S.treeFullAt = Date.now(); return d.notes; }
      if (S.all !== base) { S.treeCur = null; return fetchTree(); }               // inzwischen ganz neu geladen: sicher ist sicher
      if (!d.notes.length && !d.removed.length) return base.slice();
      var gone = new Set(d.removed), chains = new Map(), out = [];
      d.notes.forEach(function (p) {                    // Ketten: Vorgaenger -> Seiten direkt dahinter (in Listen-Reihenfolge)
        gone.add(p.id);
        var k = p.after == null ? 'start' : p.after, l = chains.get(k); if (!l) chains.set(k, l = []);
        var n = {}; Object.keys(p).forEach(function (x) { if (x !== 'after') n[x] = p[x]; }); l.push(n);
      });
      function emit(k) {                                // ohne Rekursion (lange Ketten bei vielen neuen Seiten)
        var l = chains.get(k); if (!l) return;
        chains.delete(k);
        var st = [[l, 0]];
        while (st.length) {
          var top = st[st.length - 1];
          if (top[1] >= top[0].length) { st.pop(); continue; }
          var n = top[0][top[1]++], c = chains.get(n.id);
          out.push(n);
          if (c) { chains.delete(n.id); st.push([c, 0]); }
        }
      }
      emit('start');
      base.forEach(function (p) { if (!gone.has(p.id)) { out.push(p); emit(p.id); } });
      if (chains.size) {                                // Vorgaenger unbekannt (Stand weicht ab): anhaengen, naechstes Mal ganz
        chains.forEach(function (l) { l.forEach(function (n) { out.push(n); }); });
        S.treeCur = null;
      }
      return out;
    });
  }
  function loadListNow() {
    var sh = api('GET', '/api/shared').catch(function () { return []; });      // Mit mir geteilt (aeltere Server: leer)
    // andere Saga-Instanzen (Foederation): eigene Anfrage, wartet nicht auf langsame Instanzen - kommt nach
    var my = S.fedSeq = (S.fedSeq || 0) + 1;
    var fed = api('GET', '/api/fed/shared').then(function (d) { return d && Array.isArray(d.items) ? d.items : []; }).catch(function () { return null; });
    fed.then(function (items) {
      if (items === null || my !== S.fedSeq) return;
      S.fedShared = items; S.shared = S.shared.filter(function (p) { return !remoteId(p.id); }).concat(items);
      renderTree(); renderCrumbs();                     // renderTree: auch der Leer-Hinweis rechts
    });
    return Promise.all([fetchTree(), sh]).then(function (r) {
      var list = r[0];
      S.all = list; S.pages = list.filter(function (p) { return !p.archived; });       // Archiv: nicht im Baum/Suche/Palette
      S.shared = (Array.isArray(r[1]) ? r[1] : []).concat(S.fedShared || []);
      if (!S.shared.length) {                     // nichts geteilt - oder Teilen abgeschaltet? Dann ein Hinweis statt still nichts
        api('GET', '/api/share/info').then(function (d) { var off = !d.enabled && d.received > 0; if (off !== !!S.shareOff) { S.shareOff = off; renderShared(); } })
          .catch(function () {});
      } else S.shareOff = false;
      renderTree(); renderCrumbs(); renderTagBar(); renderFiltered(); wgTree(); return list; });
  }

  // --- Editor ---------------------------------------------------------------
  function textToBlocks(t) {   // alte Klartext-Notiz -> Absaetze
    var paras = String(t || '').split(/\n{2,}/).map(function (s) { return s.trim(); }).filter(Boolean);
    return { blocks: paras.map(function (s) { return { type: 'paragraph', data: { text: HK.escapeHtml(s).replace(/\n/g, '<br>') } }; }) };
  }

  // 2.5 (bookorbit2): Editor.js speichert bei Absatz, Ueberschrift und Zitat nur die eigenen Felder - unbekannte Felder in
  // data (z. B. data.bo der aus BookOrbit uebernommenen Bloecke) gingen beim Speichern verloren. Sie werden je Block-ID
  // beim Zeichnen bzw. Aktualisieren gemerkt und beim Speichern unveraendert ergaenzt (nur, was das Werkzeug selbst nicht
  // liefert; der Server bereinigt wie immer). Den Absatz stellt Editor.js intern bereit - daher hier statt einer Huelle wie
  // hkImage. Neue Bloecke (Duplizieren, Umwandeln) haben eine neue ID und damit keine gemerkten Felder.
  // Liste (rot-web): @editorjs/list speichert nur style/meta/items - ohne den Eintrag verlor die Kapitel-Liste der
  // Buchseite (data.bo.x = "chl") beim ersten Speichern ihre Kennung und wurde nicht mehr nachgezogen.
  var KEEP_KNOWN = { paragraph: { text: 1 }, header: { text: 1, level: 1 }, quote: { text: 1, caption: 1, alignment: 1 },
    list: { style: 1, meta: 1, items: 1 } };
  function keepExtras(ed, data) {
    if (!ed || ed.hkKeep) return;
    var memo = ed.hkKeep = {};
    function note(id, type, d) {
      if (!id) return;
      var known = KEEP_KNOWN[type], x = null;
      if (known && d && typeof d === 'object') Object.keys(d).forEach(function (k) { if (!known[k] && d[k] !== undefined) (x = x || {})[k] = JSON.parse(JSON.stringify(d[k])); });
      if (x) memo[id] = { t: type, x: x }; else delete memo[id];
    }
    function noteAll(doc) { ((doc && doc.blocks) || []).forEach(function (b) { if (b) note(b.id, b.type, b.data); }); }
    noteAll(data);
    var render = ed.render.bind(ed), save = ed.save.bind(ed), upd = ed.blocks.update.bind(ed.blocks), ins = ed.blocks.insert.bind(ed.blocks);
    ed.render = function (doc) { Object.keys(memo).forEach(function (k) { delete memo[k]; }); noteAll(doc); return render(doc); };
    // fremder Block eingefuegt (applyDoc, Bug 2155): mit ID und Daten - ebenso merken
    ed.blocks.insert = function (type, d, cfg, index, focus, replace, id) {
      if (id && d) note(id, type, d);
      return ins.apply(null, arguments);
    };
    ed.blocks.update = function (id, d, tunes) {
      if (d) { var b = ed.blocks.getById && ed.blocks.getById(id); note(id, b ? b.name : (memo[id] || {}).t, d); }
      return upd.apply(null, arguments);
    };
    ed.save = function () {
      return save().then(function (o) {
        ((o && o.blocks) || []).forEach(function (b) {
          var m = b && memo[b.id];
          if (m && m.t === b.type && b.data) Object.keys(m.x).forEach(function (k) { if (!(k in b.data)) b.data[k] = JSON.parse(JSON.stringify(m.x[k])); });
        });
        return o;
      });
    };
  }

  function ensureEditor(data) {
    if (TIPTAP) {                                     // static/pm-editor.js: Tiptap hinter derselben Schnittstelle
      if (S.editor) return S.editor.render(data).then(function () { return S.editor; });
      return window.HKPmEditor.load().then(function () {
        if (!S.editor) S.editor = HKPmEditor.create({ changed: ttChanged, readOnly: readOnly, role: role, foreign: foreign,
          cur: function () { return S.cur; } });
        return S.editor.render(data);
      }).then(function () { return S.editor; });
    }
    // Werkzeugleiste (+ / Griff) der vorigen Seite schliessen: sonst blieb sie mit deren Hoehe ("top") offen und
    // schwebte auf einer leeren Seite weit unter der ersten Zeile (Notion-Gefuehl, Design-Studie)
    if (S.editor) return S.editor.isReady.then(function () { try { S.editor.toolbar.close(); } catch (e) { /* schon zu */ } return S.editor.render(data); }).then(function () { return S.editor; });
    return loadVendor().then(function () {
      openInlineSan();
      S.editor = new window.EditorJS({
        holder: 'pg-editor', data: data, minHeight: 80, autofocus: false,
        placeholder: T('Tippe „/“ für Befehle'),       // kurz und ruhig (Notion-Gefuehl); Rechtsklick-Hinweis steht in der Hilfe
        inlineToolbar: INLINE_TB,
        tools: S.tools = {
          header: { class: window.Header, inlineToolbar: true, config: { levels: [1, 2, 3, 4], defaultLevel: 2, placeholder: T('Überschrift') } },
          list: { class: window.EditorjsList, inlineToolbar: true, config: { defaultStyle: 'unordered' } },
          quote: { class: window.Quote, inlineToolbar: true, config: { quotePlaceholder: T('Zitat'), captionPlaceholder: T('Quelle') } },
          code: { class: window.HKCode || window.CodeTool, config: { placeholder: T('Code') } },   // static/code.js: Sprache + Farben
          delimiter: window.Delimiter,
          inlineCode: { class: window.InlineCode },
          marker: { class: window.Marker },
          verweis: { class: RefTool },
          buttons: { class: ButtonsTool },
          columns: { class: ColumnsTool },
          database: { class: DatabaseTool },
          tasks: { class: TasksTool },
          calendar: { class: CalendarTool },
          widget: { class: WidgetTool },                // 2.5: Widgets in Seiten (gilt auch in Spalten/Toggles)
          image: { class: hkImage(window.ImageTool), config: {                 // 2.5 (G2): Breite/Ausrichtung, fremde Felder bleiben
            endpoints: { byFile: '/api/files' }, field: 'image', additionalRequestHeaders: UPH,
            types: 'image/png,image/jpeg,image/gif,image/webp', captionPlaceholder: T('Bildunterschrift'), buttonContent: T('Bild auswählen …') } },
          attaches: { class: window.AttachesTool, config: {
            endpoint: '/api/files', field: 'file', additionalRequestHeaders: UPH,
            buttonText: T('Datei auswählen …'), errorMessage: T('Hochladen fehlgeschlagen') } },
          immich: { class: ImmichTool },
          nextcloud: { class: NextcloudTool },
          embed: { class: EmbedTool },
          table: { class: hkTable(window.Table), inlineToolbar: true, config: { rows: 2, cols: 3, withHeadings: true } },
          toggle: { class: ToggleTool, inlineToolbar: true },
          callout: { class: CalloutTool, inlineToolbar: true },
          hkdate: { class: DateInline },
          hkcolor: { class: window.HKColor },            // 2.5 (P6-1): Inline-Farben (static/editor25.js)
          hkmath: { class: window.HKMathInline },        // 2.5 (P6-1): Inline-Mathe <code class="hk-math">
          math: { class: window.HKMathTool },            // 2.5 (P6-1): Mathe-Block (KaTeX)
          hkmove: { class: window.HKMoveTune },          // 2.5 (P6-4): Verschieben nach ...
          synced: { class: window.HKSyncedTool },        // 2.5 (P6-6): synchronisierter Block (static/mention.js)
          hksync: { class: window.HKSyncTune },          // 2.5 (P6-6): Block-Menue "Als synchronisierten Block kopieren"
          hkcomment: { class: CommentTune },
          hkstyle: { class: StyleTune }, hkdup: { class: DupTune }, hklink: { class: LinkTune },
          hkconflict: { class: ConflictTune }          // 2.5 (P3): Konfliktblock aus dem Zusammenfuehren
        },
        tunes: BLOCK_TUNES,                    // Block-Menue (⋮⋮, 2.5 G5): Farbe, Duplizieren, Link, Kommentieren
        i18n: I18N,
        onChange: edChanged
      });
      $('pg-editor').addEventListener('input', function () { if (!S.loading) tryShortcut(S.editor); });
      return S.editor.isReady.then(function () {
        keepExtras(S.editor, data);
        try { new window.DragDrop(S.editor); } catch (e) { /* Ziehen ist Komfort - Editor laeuft auch ohne */ }
        return S.editor;
      });
    });
  }

  // Editor meldet eine Aenderung. Editor.js meldet auch Aenderungen, die keine sind (Verweise werden beim Oeffnen
  // beschriftet, eingebettete Datenbanken/Kalender laden nach, verschachtelte Editoren werden fertig ...). Deshalb:
  // die ERSTE Meldung nach einem gespeicherten Stand wird mit dem gespeicherten Inhalt (S.lastBlocks) verglichen -
  // nur bei echtem Unterschied "Ungespeichert" + Speichern. Weitere Meldungen (schon ungespeichert) ohne Vergleich.
  // Editor-Fassade (static/editor-doc.js): Abonnenten von HKPages.k.doc.onChange - je Meldung die betroffenen Block-IDs
  var DOC_CB = [];
  function onDocChange(cb) { DOC_CB.push(cb); return function () { var i = DOC_CB.indexOf(cb); if (i >= 0) DOC_CB.splice(i, 1); }; }
  function docChanged(ev) {
    if (!DOC_CB.length) return;
    var ids = [];
    (Array.isArray(ev) ? ev : ev ? [ev] : []).forEach(function (x) { var t = x && x.detail && x.detail.target; if (t && t.id && ids.indexOf(t.id) < 0) ids.push(t.id); });
    DOC_CB.slice().forEach(function (cb) { try { cb({ ids: ids }); } catch (e) { /* Abonnent kaputt: die anderen trotzdem */ } });
  }
  function edChanged(eapi, ev) {
    if (S.loading) return;
    if (ev) docChanged(ev);
    if (S.dirtyBody || !S.editor || !S.cur) { S.dirtyBody = true; schedule(); return; }
    var id = S.cur.id;
    if (S.baseId !== id) return;                     // Seite laedt noch - Vergleichsstand kommt gleich (openPage)
    if (S.checking) { S.recheck = true; return; }
    S.checking = true;
    S.editor.save().then(function (o) {
      S.checking = false;
      // inzwischen andere Seite geoeffnet: nichts markieren (openPage hat die alte Seite schon gespeichert, s. dort)
      if (!S.cur || S.cur.id !== id || S.baseId !== id) { S.recheck = false; return; }
      if (!o || !o.blocks || JSON.stringify(o.blocks) !== S.lastBlocks) { S.recheck = false; S.dirtyBody = true; schedule(); }
      else if (S.recheck) { S.recheck = false; edChanged(); }
    }, function () { S.checking = false; S.dirtyBody = true; schedule(); });
  }
  // Tiptap (T2): jede Aenderung ist eine Transaktion - keine Scheinaenderungen, kein Vergleich noetig (save() vergleicht
  // trotzdem mit dem gespeicherten Stand). Waehrend die Seite laedt: nur merken (Vergleichsstand kommt gleich)
  function ttChanged(ids) {
    if (!S.cur) return;
    if (S.loading || S.baseId !== S.cur.id) return;
    if (DOC_CB.length) DOC_CB.slice().forEach(function (cb) { try { cb({ ids: ids || [] }); } catch (e) { /* Abonnent kaputt */ } });
    if (liveBody()) return;                          // T5 live: der Server materialisiert selbst, kein PATCH (Doppelschreiben)
    S.dirtyBody = true; schedule();
  }
  // T5 (static/pm-live.js): Inhalt ist live gebunden - Speichern des Inhalts per PATCH entfaellt (Titel bleibt PATCH)
  function liveBody() { return !!(TIPTAP && S.editor && S.editor.live && S.editor.live()); }
  // Echte Eingabe (Tippen, Einfuegen, Ziehen) im Editor, auch in Spalten/Ausklappbar (isolate() stoppt das Ereignis
  // dort - daher Capture am document). Editor.js meldet Aenderungen erst ~400 ms spaeter (gebuendelt); eine Eingabe
  // ist aber sicher eine: sofort "ungespeichert", damit ein schneller Seitenwechsel sie mitspeichert. Waehrend die
  // Seite noch laedt (kein Vergleichsstand): merken - der Vergleichsstand enthaelt die Eingabe dann ja schon.
  document.addEventListener('input', function (e) {
    var box = $('pg-editor'), tg = e.target;
    if (!box || !tg || !tg.isContentEditable || !box.contains(tg) || !S.cur) return;
    if (!TIPTAP) noteInput(tg);
    if (S.loading || S.baseId !== S.cur.id) { S.typed = true; return; }
    if (TIPTAP) return;                              // Tiptap meldet Aenderungen als Transaktion (ttChanged)
    S.dirtyBody = true; schedule();
  }, true);
  // Bug 2155 (Editor.js): Enter/Entf/Ruecktaste/Tab aendern Bloecke teils ohne input-Ereignis (Editor.js teilt/verbindet
  // selbst) - fuer applyDoc trotzdem als Eingabe im Block zaehlen, waehrend des Anwendens als "getippt" merken
  document.addEventListener('keydown', function (e) {
    if (TIPTAP || !/^(Enter|Backspace|Delete|Tab)$/.test(e.key)) return;
    var box = $('pg-editor'), tg = e.target;
    if (!box || !tg || !tg.isContentEditable || !box.contains(tg) || !S.cur) return;
    noteInput(tg);
    if (S.loading) S.typed = true;
  }, true);
  // Block der obersten Ebene (Editor.js) zu einem Knoten im Editor - auch aus Spalten/Ausklappbar heraus
  function topBlockId(node) {
    var box = $('pg-editor'), red = box && box.querySelector('.codex-editor__redactor');
    var blk = node && (node.nodeType === 1 ? node : node.parentElement);
    blk = blk && blk.closest && blk.closest('.ce-block');
    while (blk && blk.parentElement !== red) blk = blk.parentElement ? blk.parentElement.closest('.ce-block') : null;
    return (blk && blk.dataset.id) || null;
  }
  // Eingabe zaehlen und je Block die Nummer der letzten Eingabe merken: applyDoc laesst Bloecke, in die seit dem Lesen
  // des Editors getippt wurde, unangetastet (fremde Aenderung ueberschreibt sonst die laufende Eingabe)
  function noteInput(tg) {
    S.inSeq = (S.inSeq || 0) + 1;
    var b = topBlockId(tg); if (b) (S.inAt = S.inAt || {})[b] = S.inSeq;
  }
  function schedule() {
    if (S.lost) return;                                                               // Zugriff verloren: Dialog zeigt den Text
    // gesperrt / nur Lesen: nichts speichern - ausser einer beim Sperren (423) abgelehnten Eingabe, die beim Entsperren
    // mitgeht (S.held): eine spaetere Bausteinmeldung (k.dirty, Datenbank-Block ...) darf sie nicht still verwerfen
    if (readOnly()) { if (!(S.held && S.cur && S.held === S.cur.id && S.cur.locked)) S.dirtyBody = S.dirtyTitle = false; return; }
    if (!TIPTAP) state(T('Ungespeichert …'), 'quiet');          // Tiptap (E9): beim Tippen kein Status, nur Fehler/Konflikt/offline
    clearTimeout(S.timer); S.timer = setTimeout(save, 900);
  }

  // 2.5 (clientlog1): Speichern im Ringpuffer fuer "Diagnose senden" - nur Zustand, nie Inhalt
  function slog(st, code) {
    try { if (window.HKLog) HKLog.ev('save', { st: st, s: code }); } catch (e) { /* nie stoeren */ }
  }
  // Speichern nacheinander (Warteschlange): ein zweites Speichern waehrend das erste noch laeuft, wuerde sonst
  // die veraltete Revision mitschicken -> falscher Konflikt "mit sich selbst" (z. B. bei langsamer Verbindung)
  // Bug 2155: waehrend applyDoc fremde Bloecke einarbeitet, nicht lesen/senden (halb angewandter Stand liesse den Server
  // die fremden Bloecke als "von mir geloescht" werten) - erst danach
  // (hoechstens 5 s - ein haengender Editor darf das Speichern nicht dauerhaft aufhalten)
  function applied() {
    var p = S.applyP; if (!p) return null;
    return Promise.race([p, new Promise(function (r) { setTimeout(r, 5000); })]).then(function () { if (S.applyP === p) S.applyP = null; });
  }
  function save() {
    S.saveChain = (S.saveChain || Promise.resolve()).then(applied, applied).then(saveNow, saveNow);
    return S.saveChain;
  }
  function saveNow() {
    if (!S.cur || S.conflict || S.lost || (!S.dirtyBody && !S.dirtyTitle)) return Promise.resolve();
    clearTimeout(S.timer);
    var id = S.cur.id, body = {}, pb = null;
    if (S.dirtyTitle) { body.title = $('pg-title').value; S.dirtyTitle = false; }
    if (S.dirtyBody && liveBody()) S.dirtyBody = false;
    var wantBody = !!(S.dirtyBody && S.editor), getBody = wantBody ? S.editor.save() : Promise.resolve(null);
    S.dirtyBody = false;
    if (!TIPTAP) state(T('Speichert …'), 'quiet');
    return getBody.then(function (out) {
      // W01: Editor.js liefert bei einem Fehler im Block nichts - nicht still als "nichts zu speichern" werten
      if (wantBody && !(out && Array.isArray(out.blocks))) { S.dirtyBody = true; throw new Error(T('Inhalt konnte nicht gelesen werden')); }
      if (out) { body.body = JSON.stringify(out); body.format = 'blocks'; }
      if (!Object.keys(body).length) return;
      if (S.cur && S.cur.id === id && !S.force && S.cur.rev != null) body.rev = S.cur.rev;   // Konflikterkennung
      // 2.5 (P3 Stufe 1): der Server fuehrt fremde Zwischenaenderungen blockweise zusammen statt 409 (docs/APP-API.md
      // "Gleichzeitig bearbeiten"); base "sent": eigene Basis ist die zuletzt eingereichte Fassung (weitergeschrieben,
      // waehrend die vorige Antwort unterwegs war)
      var sentStr = out ? JSON.stringify(out.blocks) : null, sentTitle = 'title' in body ? body.title : null;
      if (body.rev != null && mergeable()) { body.merge = 1; if (S.baseSent && S.baseSent.id === id && S.baseSent.rev === body.rev) body.base = 'sent'; }
      // Bug 2155: Bloecke, die applyDoc beim Einarbeiten fremder Aenderungen lokal behalten hat, beruhen auf einer anderen
      // Basis als der Rest (APP-API "Rebase" 4: bases {Block-ID: rev})
      pb = S.pendBases && S.pendBases.id === id ? S.pendBases : null; S.pendBases = null;
      if (pb && body.merge && body.body) body.bases = pb.m;
      S.baseSent = null;
      S.force = false;
      if (S.overwrite) { body.overwrite = true; S.overwrite = false; }       // "Meine Version behalten": andere Fassung als Version sichern
      S.inflight = (S.inflight || 0) + 1;                                    // Live: waehrenddessen nicht still neu laden
      var done = function () { S.inflight = Math.max(0, (S.inflight || 1) - 1); };
      var req = api('PATCH', '/api/notes/' + id, body); req.then(done, done);
      return req.then(function (d) {
        if (S.cur && S.cur.id === id && d.rev != null) S.cur.rev = d.rev;
        if (S.held === id) S.held = null;
        var wait = d.merged && S.cur && S.cur.id === id ? mergedReply(id, d, sentStr, sentTitle) : null;   // Warteschlange wartet (Bug 2155)
        if (d.merged) slog('merged');
        if (window.HKMention) HKMention.saved(d);                       // 2.5 (P6-6): Durchschreiben, neue Kopien nachladen
        if (S.cur && S.cur.id === id && d.updated) S.cur.updated = d.updated;
        if (S.cur && S.cur.id === id && S.cur.updated_by && !S.cur.updated_by.me) { S.cur.updated_by = { me: true }; applyMeta(); }
        var p = byId(id); if (p) { p.updated = d.updated; if ('title' in body) p.title = body.title.trim(); }
        if (out && /"widget"/.test(body.body || '')) setTimeout(loadWidgets, 0);      // Widgets: Werte zum gespeicherten Stand
        if (!S.dirtyBody && !S.dirtyTitle) state(T('Gespeichert ✓ {time}', { time: HK.fUpd.format(new Date(d.updated * 1000)) }), 'ok quiet');
        if (!remoteId(id)) { S.ckId = id; clearTimeout(S.ckTimer); S.ckTimer = setTimeout(function () { checkpoint('pause'); }, CK_PAUSE); }
        if ('title' in body) { if (S.cur && S.cur.id === id) S.cur.title = d.merged && typeof d.title === 'string' ? d.title : body.title.trim(); renderTree(); renderCrumbs(); setLocation(); }
        return Promise.resolve(wait).then(function () {
          if (S.remoteAfter && S.cur && S.cur.id === id && S.remoteAfter > (d.rev || 0)) setTimeout(function () { liveApply(null); }, 0);   // fremde Aenderung nach diesem Stand
        });
      });
    }).catch(function (err) {
      if (pb && body.bases && !S.pendBases) S.pendBases = pb;          // nicht angekommen: Basen fuer den naechsten Versuch
      S.dirtyBody = S.dirtyBody || !!body.body || (wantBody && !body.body); S.dirtyTitle = S.dirtyTitle || 'title' in body;
      if (body.body) S.lastBlocks = null;      // nicht angekommen: der naechste Versuch darf nicht als "unveraendert" entfallen (offline -> online)
      if (!err.status && err.message !== 'conflict' && navigator.onLine !== false) slog('error', 0);   // ohne Anfrage (Editor-Inhalt nicht lesbar); Antworten erfasst clientlog.js
      if (err.message === 'conflict') { S.conflict = true; showConflict(err.data && err.data.by); state(T('Nicht gespeichert – Seite wurde zwischenzeitlich geändert'), 'err'); return; }
      // Freigabe entzogen, Teilen abgeschaltet (404) oder Rolle auf Lesen gefallen (403): verstaendlich melden, Text retten
      if ((err.status === 404 || err.status === 403) && S.cur && S.cur.id === id && foreign()) { lostAccess(err.status); return; }
      // 423: anderswo gesperrt (Ereignis verpasst) - Sperre zeigen (Schloss, Titel/Inhalt schreibgeschuetzt); die Eingabe
      // bleibt ungespeichert vorgemerkt und geht beim Entsperren (Schloss) mit, statt bei jeder Taste erneut abgelehnt zu werden
      if (err.status === 423 && S.cur && S.cur.id === id) {
        S.held = id;
        if (!S.cur.locked) { S.cur.locked = true; var lp = byId(id); if (lp) lp.locked = true; applyLock(); }
        state(T('Nicht gespeichert: {err}', { err: err.message }), 'err'); lockHint(); return;
      }
      if (navigator.onLine === false) { state(T('Gespeichert ✓'), 'quiet'); return; }      // zeigt den Offline-Hinweis (s. state)
      state(T('Nicht gespeichert: {err}', { err: err.message }), 'err');
    });
  }
  // 2.4: Versionen beim Bearbeiten - der Server sichert beim Speichern hoechstens alle 5 Minuten den vorigen Stand. Damit
  // auch der zuletzt bearbeitete Stand im Verlauf landet: nach einer Pause (2 Minuten ohne Speichern) und beim Verlassen
  // der Seite (andere Seite, Tab im Hintergrund, Schliessen) den aktuellen Stand sichern lassen (Server drosselt).
  var CK_PAUSE = 120000;
  function checkpoint(why) {
    var id = S.ckId;
    clearTimeout(S.ckTimer);
    if (!id) return Promise.resolve();
    S.ckId = null;
    return save().then(function () { return api('POST', '/api/notes/' + id + '/versions/checkpoint', { why: why }); }).catch(function () {});
  }
  // Bugs-DB 2256: Hinweis-Leisten (Konflikt, "geaendert") direkt UNTER die Kopfleiste setzen - als erstes Kind von #page
  // lagen sie davor und wurden von der klebenden .page-bar (gleicher z-index, spaeter im DOM) verdeckt
  function topNote(bar) { var pg = $('page'), pb = pg.querySelector(':scope > .page-bar'); pg.insertBefore(bar, pb ? pb.nextSibling : pg.firstChild); }
  // Konflikt: jemand (anderer Tab, Peek, spaeter andere Person) hat Titel/Inhalt inzwischen geaendert
  function showConflict(by) {
    clearRemote();                                   // Live-Hinweis "X hat diese Seite geaendert" geht im Konflikt auf
    var bar = $('pg-conflict');
    if (!bar) { bar = el('div', 'pg-conflict'); bar.id = 'pg-conflict'; bar.setAttribute('role', 'alert'); topNote(bar); }
    bar.textContent = '';
    bar.appendChild(el('span', 'pgc-t', by ? T('⚠ {name} hat diese Seite gerade geändert. Deine letzten Änderungen sind noch nicht gespeichert.', { name: by })
                                           : T('⚠ Diese Seite wurde inzwischen an anderer Stelle geändert. Deine letzten Änderungen sind noch nicht gespeichert.')));
    // Hauptknopf: neue Version laden - der eigene, nicht gespeicherte Text bleibt danach zum Kopieren sichtbar
    var load = el('button', 'btn btn-primary', T('Neue Version laden')); load.type = 'button';
    load.addEventListener('click', function () {
      var draft = draftText(), id = S.cur.id;
      clearConflict(); S.dirtyBody = S.dirtyTitle = false;
      openPage(id).then(function () {
        if (draft) showDraft(T('Dein Entwurf'), T('Die neue Version ist geladen. Dein nicht gespeicherter Text steht unten – kopiere, was du behalten willst.'), draft);
      });
    });
    // Ueberschreiben nur mit Rueckfrage; die andere Fassung sichert der Server als Version (mit Autor)
    var keep = el('button', 'btn', T('Meine Version behalten')); keep.type = 'button';
    keep.addEventListener('click', function () {
      HK.ask({ title: by ? T('Änderungen von {name} überschreiben?', { name: by }) : T('Andere Änderungen überschreiben?'),
               text: by ? T('Die Fassung von {name} bleibt in den Versionen erhalten.', { name: by }) : T('Die andere Fassung bleibt in den Versionen erhalten.'),
               ok: T('Überschreiben'), danger: true }).then(function (yes) {
        if (!yes) return;
        clearConflict(); S.force = true; S.overwrite = true; S.dirtyBody = true; S.dirtyTitle = true; save();
      });
    });
    bar.appendChild(load); bar.appendChild(keep);
  }
  // Eigener Text der offenen Seite als Klartext (Titel + Bloecke, so wie sie gerade im Editor stehen)
  function draftText() {
    if (TIPTAP && S.editor && S.editor.text) { var tt = $('pg-title').value.trim(), bd = S.editor.text(); return ((tt ? tt + '\n\n' : '') + bd).trim(); }
    var red = $('pg-editor').querySelector('.codex-editor__redactor'), out = [];
    if (red) [].forEach.call(red.children, function (b) {
      var c = b.querySelector('.ce-block__content'); var t = c ? (c.innerText || '').trim() : '';
      if (t) out.push(t);
    });
    var title = $('pg-title').value.trim();
    return ((title ? title + '\n\n' : '') + out.join('\n\n')).trim();
  }
  // Text zum Kopieren zeigen (Entwurf nach Konflikt, Zugriff verloren) - einheitlich: Titel, kurzer Text, Textfeld (nur so
  // hoch wie noetig, hoechstens ~40 % der Hoehe), Hauptknopf "Kopieren", zweiter Knopf "Schliessen" (kein zweites x oben)
  function showDraft(title, text, draft, onClose) {
    var cp = null;
    openModal(title, function (body) {
      var box = el('div', 'pub-dlg draft-dlg'); body.appendChild(box);
      box.appendChild(el('p', 'draft-t', text));
      var ta = el('textarea', 'hk-in draft-ta'); ta.readOnly = true; ta.value = draft; ta.rows = 2; ta.setAttribute('aria-label', T('Dein Text'));
      box.appendChild(ta);
      var bar = el('div', 'hk-actions');
      bar.appendChild(pubBtn(T('Schließen'), closeModal));
      cp = pubBtn(T('Kopieren'), function () {
        ta.select();
        (navigator.clipboard ? navigator.clipboard.writeText(draft) : Promise.reject(new Error('x')))
          .then(function () { HK.toast(T('Text kopiert')); }, function () { try { document.execCommand('copy'); HK.toast(T('Text kopiert')); } catch (e) { /* markiert */ } });
      }, 'btn-primary');
      bar.appendChild(cp);
      box.appendChild(bar);
      requestAnimationFrame(function () { ta.style.height = 'auto'; ta.style.height = (ta.scrollHeight + 2) + 'px'; });
    }, true);
    $('pg-modal').classList.add('no-x');
    if (cp) cp.focus();
    S.modalClose = onClose || null;
  }
  function lostAccess(status) {
    if (S.lost) return;
    var id = S.cur.id, draft = draftText();
    S.lost = true; clearTimeout(S.timer); S.dirtyBody = S.dirtyTitle = false;
    clearConflict();                                   // kein Konflikt-Banner mehr neben "Nur noch lesen" / "Kein Zugriff"
    state(T('Nicht gespeichert'), 'err');
    showDraft(status === 403 ? T('Nur noch lesen') : T('Kein Zugriff mehr'),
      status === 403 ? T('Du darfst diese Seite nicht mehr bearbeiten. Dein letzter Text ist unten – kopiere ihn, wenn du ihn behalten willst.')
                     : T('Du hast keinen Zugriff mehr auf diese Seite. Dein letzter Text ist unten – kopiere ihn, wenn du ihn behalten willst.'),
      draft, function () { S.lost = false; });
    // Neuen Zustand sofort zeigen (hinter dem Dialog): 403 -> schreibgeschuetzt mit neuem Etikett, 404 -> "Kein Zugriff"
    loadList().then(function () { return openPage(id); });
  }
  // Rolle/Zugriff einer fremden Seite still neu pruefen (Rueckkehr in den Tab, Fehler beim Kommentieren): geaenderte Rolle
  // oder Sperre -> Seite neu oeffnen (Etikett, Schreibschutz), kein Zugriff mehr -> eigene Ansicht
  var recheckT = 0;
  function recheck(force) {
    var c = S.cur, now = Date.now();
    if (!c || !foreign() || S.lost || S.conflict || S.loading || S.dirtyBody || S.dirtyTitle || !$('pg-modal').hidden) return Promise.resolve();
    if (!force && now - recheckT < 5000) return Promise.resolve();
    recheckT = now;
    var id = c.id;
    return api('GET', '/api/notes/' + id).then(function (n) {
      if (!S.cur || S.cur.id !== id) return;
      if ((n.role || 'owner') !== role() || !!n.locked !== !!S.cur.locked) return loadList().then(function () { return openPage(id); });
    }).catch(function (err) {
      if ((err.status === 404 || err.status === 403) && S.cur && S.cur.id === id) return loadList().then(function () { noAccess(id); });
    });
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden) recheck(); });
  window.addEventListener('focus', function () { recheck(); });
  // "Zu Mit mir geteilt": Bereich in der Seitenleiste zeigen (Handy: Schublade) und den ersten Eintrag fokussieren
  function goShared() {
    var box = $('pg-shared-box'), ul = $('pg-shared-tree'); if (!box || !ul) return;
    box.hidden = false;
    if (!ul.querySelector('.pg-go') && !ul.querySelector('.pg-tree-empty')) {
      var e = el('li', 'pg-tree-empty', T('Zurzeit ist nichts mit dir geteilt. Gibt dir jemand eine Seite frei, erscheint sie hier.')); e.setAttribute('role', 'treeitem'); e.setAttribute('aria-disabled', 'true'); ul.appendChild(e);
    }
    drawer(true);
    var f = ul.querySelector('[role="treeitem"]');
    box.scrollIntoView({ block: 'nearest' });
    box.classList.remove('hk-flash'); void box.offsetWidth; box.classList.add('hk-flash');
    setTimeout(function () { box.classList.remove('hk-flash'); }, 1600);
    if (f) HK.treeNav.focus(ul, f);
  }
  // Seite nicht (mehr) erreichbar: eigener Hinweis statt "Noch keine Seiten" - ohne Titel/Symbol der Seite, mit
  // "Erneut versuchen" und "Zu Mit mir geteilt"
  function noAccess(id) {
    S.cur = null; $('page').hidden = true;
    var box = $('pg-noaccess');
    if (!box) {
      box = el('div', 'pages-empty pg-noaccess'); box.id = 'pg-noaccess'; box.setAttribute('role', 'status');
      var ic = el('div', 'pg-na-ic', '🔒'); ic.setAttribute('aria-hidden', 'true'); box.appendChild(ic);
      box.appendChild(el('p', 'pg-na-t', T('Kein Zugriff auf diese Seite')));
      box.appendChild(el('p', 'pg-na-x', T('Die Seite gibt es nicht (mehr), oder sie ist nicht (mehr) mit dir geteilt.')));
      var acts = el('div', 'pg-na-acts');
      var rt = el('button', 'btn btn-primary pg-na-retry', T('Erneut versuchen')); rt.type = 'button';
      rt.addEventListener('click', function () { var t = +box.dataset.id; if (t) loadList().then(function () { return openPage(t); }); });
      var gs = el('button', 'btn pg-na-shared', T('Zu „Mit mir geteilt“')); gs.type = 'button';
      gs.addEventListener('click', goShared);
      // eigene Seite im Papierkorb (direkt oder mit der Elternseite): dorthin bzw. gleich wiederherstellen (BUG-056)
      var rs = el('button', 'btn btn-primary pg-na-restore', T('Wiederherstellen')); rs.type = 'button'; rs.hidden = true;
      rs.addEventListener('click', function () {
        var t = +box.dataset.id;
        api('POST', '/api/trash/' + t + '/restore').then(loadList).then(function () { box.hidden = true; return openPage(t); })
          .catch(function (err) { HK.toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
      });
      var tb = el('button', 'btn pg-na-trash', T('Papierkorb öffnen')); tb.type = 'button'; tb.hidden = true;
      tb.addEventListener('click', function () { box.hidden = true; showTrash(); });
      acts.appendChild(rs); acts.appendChild(rt); acts.appendChild(tb); acts.appendChild(gs); box.appendChild(acts);
      $('pg-empty').parentNode.insertBefore(box, $('pg-empty'));
    }
    box.dataset.id = id ? String(id) : '';
    box.querySelector('.pg-na-retry').hidden = !id;
    box.querySelector('.pg-na-t').textContent = T('Kein Zugriff auf diese Seite');
    box.querySelector('.pg-na-x').textContent = T('Die Seite gibt es nicht (mehr), oder sie ist nicht (mehr) mit dir geteilt.');
    box.querySelector('.pg-na-restore').hidden = true; box.querySelector('.pg-na-trash').hidden = true;
    box.hidden = false; $('pg-empty').hidden = true; document.title = T('Kein Zugriff') + ' · Saga';
    renderTree();
    if (id && !remoteId(id) && !EMBED) api('GET', '/api/trash').then(function (list) {
      if (box.dataset.id !== String(id) || box.hidden || !list.length) return;
      var hit = list.filter(function (p) { return p.id === id; })[0];
      box.querySelector('.pg-na-trash').hidden = false;
      if (hit) {
        box.querySelector('.pg-na-t').textContent = T('„{name}“ liegt im Papierkorb', { name: label(hit) });
        box.querySelector('.pg-na-x').textContent = T('Du kannst die Seite wiederherstellen.');
        box.querySelector('.pg-na-restore').hidden = false; box.querySelector('.pg-na-retry').hidden = true;
      } else {
        box.querySelector('.pg-na-x').textContent = T('Die Seite gibt es nicht (mehr), sie liegt mit einer übergeordneten Seite im Papierkorb, oder sie ist nicht (mehr) mit dir geteilt.');
      }
    }).catch(function () { /* nur Zusatzhinweis */ });
  }
  function clearConflict() { S.conflict = false; var b = $('pg-conflict'); if (b) b.remove(); }

  // Browser-Tab-Titel und Direktlink (/notes#<id>) aktuell halten
  function setLocation() {
    var h1 = $('pg-h1'); if (h1) h1.textContent = S.cur ? label(S.cur) : '';          // Bughunt D21: Ueberschrift fuer Screenreader
    if (!S.cur) { document.title = T('Seiten') + ' · Saga'; return; }
    document.title = (ti(S.cur.icon) ? ti(S.cur.icon) + ' ' : '') + label(S.cur) + ' · ' + T('Seiten');
    if (parseInt(location.hash.slice(1), 10) === S.cur.id) return;                 // auch "#12:block" = diese Seite
    if (!EMBED && /^#-?\d/.test(location.hash)) history.pushState(null, '', '#' + S.cur.id);   // Zurueck/Vor wie im Browser
    else history.replaceState(null, '', '#' + S.cur.id);
  }

  function openPage(id) {
    drawer(false);                                  // Handy: Seitenleiste (Schublade) schliessen, Inhalt zeigen
    if (S.ckId && S.ckId !== id) checkpoint('leave');   // 2.4: andere Seite -> zuletzt bearbeiteten Stand sichern
    // Review Runde 2: schnelles Wechseln - nur das zuletzt angeforderte Oeffnen gilt (Antworten koennen sich ueberholen),
    // und der Editor zeichnet nacheinander (sonst konnte Inhalt einer Seite unter einer anderen landen)
    var seq = S.openSeq = (S.openSeq || 0) + 1; S.wantId = id;
    var prev = S.cur && S.cur.id !== id ? S.cur.id : null;
    return save().then(function () {
      if (prev && freshGet(prev)) freshDrop(prev).then(function (gone) { if (gone) loadList(); });   // fix27 E4
      return api('GET', '/api/notes/' + id);
    }).then(function (n) {
      if (seq !== S.openSeq) return null;
      S.cur = n; S.loading = true; uploadNote();
      if (window.HKMention) HKMention.setPeople(n.people);            // 2.5 (P6-5): Namen der Erwaehnungen
      var na = $('pg-noaccess'); if (na) na.hidden = true;
      document.dispatchEvent(new CustomEvent('hk-page-open', { detail: { id: n.id } }));
      $('page').hidden = false; $('pg-empty').hidden = true;
      $('pg-title').value = n.title || '';
      var fr = freshGet(n.id); $('pg-title').placeholder = fr && fr.ph ? fr.ph : T('Unbenannt');      // fix27 E4: Vorlagenname
      showIcon(n.icon); showCover(); $('page').classList.toggle('wide', !!n.wide); applyFont(n);
      var data;
      try { data = n.format === 'blocks' ? JSON.parse(n.body || '{"blocks":[]}') : textToBlocks(n.body); }
      catch (e) { data = { blocks: [] }; }
      S.ncKeys = ncKeys(data); S.ncStat = null;        // Nextcloud-Bloecke dieser Seite (Schutz beim Einfuegen fremder Bloecke)
      if (HK.nc && !S.ncMe) HK.nc.info().then(function (s) { S.ncMe = s.me; }).catch(function () {});
      ancestors(id).forEach(function (a) { S.open[a.id] = true; }); saveOpen();
      if (!EMBED) HK.store('hk-pg-last', String(id));
      setLocation();
      renderTree(); renderCrumbs();
      // nur Lesen/Kommentieren: kein "Gespeichert" (man speichert ja nichts) - die Kopfzeile nennt die Rolle
      state(n.updated && (!n.role || n.role === 'owner' || n.role === 'edit') ? T('Gespeichert ✓ {time}', { time: HK.fUpd.format(new Date(n.updated * 1000)) }) : '', 'ok quiet');
      applyKind();      // Ansicht (Datenbank / Zeile / Seite) sofort umschalten, nicht erst nach dem Rendern
      var q = S.renderQ = (S.renderQ || Promise.resolve()).catch(function () {}).then(function () {
        return seq === S.openSeq ? ensureEditor(data) : null;      // inzwischen andere Seite angefordert: nicht zeichnen
      });
      return q;
    }).then(function () { if (seq === S.openSeq) S.loading = false; })
      .catch(function (err) {
        if (seq !== S.openSeq) return;
        S.loading = false;
        if (err.status === 404 || err.status === 403) { noAccess(id); return; }
        HK.toast(T('Seite konnte nicht geöffnet werden: {err}', { err: err.message }));
      });
  }

  // Tasten, die zwischen "Leere Seite" und dem Fokus im Titel getippt werden (Server-Antwort + Editor brauchen bis
  // ~1,5 s), sammeln statt verlieren - danach in den Titel (BUG-047). Liefert eine Stopp-Funktion -> gesammelter Text.
  function titleBuffer(init) {
    var buf = init || '';
    function kd(e) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
      var a = document.activeElement;
      if (a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))) return;
      if (e.key.length === 1) { buf += e.key; e.preventDefault(); }
      else if (e.key === 'Backspace' && buf) { buf = buf.slice(0, -1); e.preventDefault(); }
    }
    document.addEventListener('keydown', kd, true);
    return function () { document.removeEventListener('keydown', kd, true); return buf; };
  }
  function focusTitle(extra) {
    var t = $('pg-title'); t.focus();
    if (extra && !readOnly()) { t.value += extra; S.dirtyTitle = true; schedule(); }
    try { t.setSelectionRange(t.value.length, t.value.length); } catch (e) { /* egal */ }
  }
  // Fix27 #15: "+" an einer geteilten Seite (auch eines anderen Servers) legt nicht mehr sofort eine leere Unterseite an,
  // sondern fragt kurz - mit Hinweis, wem die Unterseite gehoert (Verklicken hinterliess leere Seiten beim Eigentuemer)
  function sharedPlusMenu(anchor, p) {
    var rem = remoteId(p.id), host = (p.remote || {}).host || '';
    HK.openMenu(anchor, function (m) {
      m.appendChild(HK.menuItem(T('Leere Unterseite'), function () { newPage(p.id); }, { ic: 'file' }));
      m.appendChild(el('div', 'menu-hint', rem ? T('Die Unterseite entsteht bei der Person, die die Seite geteilt hat (auf {host}). Vorlagen und Galerie gehen dort noch nicht.', { host: host })
        : T('Die Unterseite gehört der Person, die die Seite geteilt hat.')));
    });
  }
  // noLink (Bug 2151): der Server setzt sonst einen Verweis ans Ende der Elternseite - nicht, wo die neue Seite schon
  // sichtbar ist (Unterseiten-Block)
  function newPage(parentId, typed, noLink) {
    var stop = titleBuffer(typed), req = { parent_id: parentId || null };
    if (noLink) req.link = false;
    return save().then(function () { return api('POST', '/api/notes', req); })
      .then(function (d) { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList().then(function () { return openPage(d.id); }); })
      .then(function () { focusTitle(stop()); })
      .catch(function (err) { stop(); HK.toast(T('Seite nicht angelegt: {err}', { err: err.message })); });
  }

  // Nur speichern, wenn sich der Inhalt wirklich geaendert hat (Editor.js meldet beim Laden teils "Aenderungen")
  var _origSave = save;
  save = function () {
    if (S.applyP) return applied().then(function () { return save(); });   // Bug 2155: erst nach dem Einarbeiten vergleichen
    if (S.dirtyBody && S.editor && !S.dirtyTitle) {
      return S.editor.save().then(function (o) {
        if (JSON.stringify(o.blocks) === S.lastBlocks) { S.dirtyBody = false; clearTimeout(S.timer); state(T('Gespeichert ✓'), 'ok quiet'); return; }
        S.lastBlocks = JSON.stringify(o.blocks);
        return _origSave();
      });
    }
    if (S.dirtyBody && S.editor) return S.editor.save().then(function (o) { S.lastBlocks = JSON.stringify(o.blocks); return _origSave(); });
    return _origSave();
  };
  var _origOpen = openPage;
  openPage = function (id) {
    if (S.conflict && S.cur && S.cur.id !== id && !confirm(T('Auf dieser Seite gibt es einen Speicher-Konflikt. Seite trotzdem wechseln? Deine ungespeicherten Änderungen gehen verloren.'))) return Promise.resolve();
    clearConflict();
    // Vergleich der alten Seite laeuft noch (Aenderung gemeldet, aber noch nicht markiert): sicherheitshalber markieren -
    // save() in _origOpen vergleicht ohnehin mit dem gespeicherten Stand und speichert nur bei echtem Unterschied
    if (S.checking && S.cur && S.baseId === S.cur.id) S.dirtyBody = true;
    S.baseId = null; S.typed = false;
    $('pg-trash').hidden = true; hideView();
    if (PK.id) closePeek();
    return _origOpen(id).then(function () {
      S.pendBases = null;                     // gehoerte zur vorigen Seite bzw. zum vorigen Laden (dort schon gespeichert)
      // erst jetzt: ein noch laufendes applyDoc der vorigen Seite braucht die Eingabe-Marken bis zum Speichern (Pruefung 2155)
      S.inAt = {};
      if (S.cur) { S.loading = true; decorateLinks(); S.loading = false; renderTags(); loadBacklinks(S.cur.id); rememberRecent(S.cur.id); archiveBar(); applyLock(); applyPublic(); applyShare(); applyMeta(); }
      var bm = location.hash.match(/^#(-?\d+):(.+)$/); if (bm && S.cur && +bm[1] === S.cur.id) setTimeout(function () { showBlock(decodeURIComponent(bm[2])); }, 150);
      if (EMBED && S.cur && !S.cur.title) $('pg-title').focus();      // neue Karte im Peek: gleich den Namen tippen
      if (!S.editor) return;
      // Vergleichsstand erst, wenn auch die verschachtelten Editoren (Spalten, Ausklappbar) fertig und beschriftet sind
      var cur = S.cur && S.cur.id;
      return Promise.all((S.eds || []).filter(function (x) { return x.holder.isConnected; }).map(function (x) { return x.ed.isReady; }))
        .then(function () { return new Promise(function (r) { setTimeout(r, 30); }); })
        .then(function () { return S.editor.save(); })
        .then(function (o) { return o && o.blocks ? JSON.stringify(o.blocks) : null; }, function () { return null; })
        .then(function (base) {
          if (!S.cur || S.cur.id !== cur) return;               // inzwischen andere Seite
          S.lastBlocks = base; S.baseId = cur;                  // null (Fehler): kein Vergleich, jede Meldung speichert
          document.dispatchEvent(new CustomEvent('hk-page-ready', { detail: { id: cur } }));      // Kommentare: Zahlen an die Bloecke
          // schon waehrend des Ladens getippt: steckt im Vergleichsstand, ist aber nicht gespeichert -> jetzt speichern
          if (S.typed) { S.typed = false; S.lastBlocks = null; S.dirtyBody = true; schedule(); }
        });
    });
  };

  // --- Kopfbereich: Titel, Icon, Menue, Vollbild ------------------------------
  $('pg-title').addEventListener('input', function () { S.dirtyTitle = true; schedule(); });
  $('pg-title').addEventListener('keydown', function (e) {
    // Enter (und Pfeil runter am Titelende): Schreibmarke an den Anfang des ersten Blocks - wie Editor.js, auch im neuen
    // Editor (live: leere Seite ohne Block, Testlabor 2.11.). Text rechts der Marke bleibt im Titel.
    var down = e.key === 'ArrowDown' && !e.shiftKey && this.selectionStart === this.value.length && this.selectionEnd === this.value.length;
    if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey || !(e.key === 'Enter' || down)) return;
    if (!S.editor || readOnly()) { if (e.key === 'Enter') { e.preventDefault(); save(); } return; }
    e.preventDefault(); if (e.key === 'Enter') save();
    try { S.editor.caret.setToFirstBlock('start'); } catch (x) { /* Editor noch nicht bereit */ }
  });
  $('pg-title').addEventListener('blur', function () { save(); });

  var EMOJI = ['📄', '📝', '📌', '📚', '💡', '✅', '🗂️', '📅', '🧭', '🛠️', '🖥️', '🌐', '🔐', '🔑', '🧪', '🐛',
               '🚀', '⚙️', '📦', '🗄️', '☁️', '🧾', '💶', '📊', '🎯', '⭐', '❤️', '🏠', '👪', '✈️', '🎮', '🍳'];
  $('pg-icon').addEventListener('click', function () {
    var btn = this; if (readOnly() || !remCap(S.cur, 'db')) return;
    HK.openMenu(btn, function (m) {
      m.appendChild(HK.menuLabel(T('Icon')));
      var g = el('div', 'emoji-grid');
      EMOJI.forEach(function (e) {
        var b = el('button', 'emoji', e); b.type = 'button'; b.setAttribute('aria-label', T('Icon {e}', { e: e }));
        b.addEventListener('click', function () { HK.closeMenu(); setIcon(e); });
        g.appendChild(b);
      });
      m.appendChild(g);
      if (remCap(S.cur, 'siegel1')) siegelSection(m);       // 2.5 (Bug 2156); fremde Server erst, wenn sie die Siegel kennen
      m.appendChild(HK.menuItem(T('🖼 Eigenes Bild hochladen …'), function () { pickImage('icon'); }));
      if (HK.immichPick && !foreign()) m.appendChild(HK.menuItem(T('📷 Aus Immich …'), function () {
        var id = S.cur.id;
        HK.immichPick(function (url) { api('PATCH', '/api/notes/' + id, { icon: url }).then(function () { setIconLocal(id, url); HK.toast(T('Icon gespeichert')); }); });
      }));
      if (S.cur && S.cur.icon) m.appendChild(HK.menuItem(T('Icon entfernen'), function () { setIcon(''); }));
    });
  });
  // 2.5 (Bug 2156): Saga-Siegel im Symbol-Menue - Farbe (Radiogruppe, gemerkt), Suche nach Namen, Raster der Motive
  // (Pfeiltasten, Pos1/Ende; nur ein Knopf in der Tab-Reihenfolge). Liste von /api/siegel (Namen in der Kontosprache).
  var SIEGEL = null;
  function siegelList() { return SIEGEL ? Promise.resolve(SIEGEL) : api('GET', '/api/siegel').then(function (d) { SIEGEL = d; return d; }); }
  function siegelSection(m) {
    m.appendChild(HK.menuLabel(T('Saga-Siegel')));
    var box = el('div', 'sgl-box'); m.appendChild(box);
    siegelList().then(function (d) { if (box.isConnected) siegelBuild(box, d); })
      .catch(function () { box.appendChild(el('div', 'menu-hint', T('Saga-Siegel nicht geladen.'))); });
  }
  function siegelBuild(box, d) {
    var cur = S.cur && isSiegel(S.cur.icon) ? S.cur.icon.split('/') : null;     // ['', 'siegel', farbe, motiv.svg]
    var ids = d.colors.map(function (c) { return c.id; });
    var farbe = cur ? cur[2] : HK.store('hk-siegel-farbe');
    if (ids.indexOf(farbe) < 0) farbe = ids[0];
    var path = function (mo) { return d.path.replace('{color}', farbe).replace('{motif}', mo); };
    var rg = el('div', 'sgl-colors'); rg.setAttribute('role', 'radiogroup'); rg.setAttribute('aria-label', T('Farbe der Siegel'));
    var q = el('input', 'sgl-q'); q.type = 'search'; q.placeholder = T('Siegel suchen …'); q.setAttribute('aria-label', T('Siegel suchen …'));
    var grid = el('div', 'sgl-grid'); grid.setAttribute('role', 'group'); grid.setAttribute('aria-label', T('Saga-Siegel'));
    var none = el('div', 'menu-hint sgl-none', T('Kein Siegel gefunden.')); none.hidden = true;
    var cbs = d.colors.map(function (c) {
      var b = el('button', 'sgl-c sgl-c-' + c.id, c.label); b.type = 'button'; b.setAttribute('role', 'radio');
      b.addEventListener('click', function () { pick(c.id); b.focus(); });
      b.addEventListener('keydown', function (e) {
        var k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!k) return;
        e.preventDefault(); var n = cbs[(cbs.indexOf(b) + k + cbs.length) % cbs.length]; n.click();
      });
      rg.appendChild(b); return b;
    });
    var btns = d.motifs.map(function (mo) {
      var b = el('button', 'sgl-m'); b.type = 'button'; b.dataset.m = mo.id; b.dataset.q = (mo.label + ' ' + mo.id).toLowerCase();
      var im = el('img'); im.alt = ''; im.decoding = 'async'; im.width = 40; im.height = 40; b.appendChild(im);
      b.addEventListener('click', function () { HK.store('hk-siegel-farbe', farbe); HK.closeMenu(); setIcon(path(mo.id)); });
      b.addEventListener('keydown', nav);
      grid.appendChild(b); return b;
    });
    function label(b) { var mo = d.motifs.filter(function (x) { return x.id === b.dataset.m; })[0]; return mo ? mo.label : b.dataset.m; }
    function pick(f) {
      farbe = f; HK.store('hk-siegel-farbe', f);
      var fl = d.colors.filter(function (c) { return c.id === f; })[0].label;
      cbs.forEach(function (b, i) { var on = ids[i] === f; b.setAttribute('aria-checked', on ? 'true' : 'false'); b.tabIndex = on ? 0 : -1; });
      btns.forEach(function (b) {
        var p = path(b.dataset.m), on = !!(S.cur && S.cur.icon === p);
        b.querySelector('img').src = p; b.title = label(b) + ' (' + fl + ')';
        b.setAttribute('aria-label', T('Siegel {name}', { name: b.title })); b.setAttribute('aria-pressed', on ? 'true' : 'false');
        b.classList.toggle('on', on);
      });
    }
    function shown() { return btns.filter(function (b) { return !b.hidden; }); }
    function roving(t) { btns.forEach(function (b) { b.tabIndex = b === t ? 0 : -1; }); }
    function nav(e) {
      var v = shown(), i = v.indexOf(e.currentTarget); if (i < 0) return;
      var cols = Math.max(1, Math.round(grid.clientWidth / (e.currentTarget.offsetWidth || 1)));
      var n = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols, Home: 0, End: v.length - 1 }[e.key];
      if (n === undefined) return;
      e.preventDefault(); e.stopPropagation();
      var t = v[Math.max(0, Math.min(v.length - 1, n))]; roving(t); t.focus();
    }
    q.addEventListener('input', function () {
      var s = q.value.trim().toLowerCase();
      btns.forEach(function (b) { b.hidden = !!s && b.dataset.q.indexOf(s) < 0; });
      var v = shown(); none.hidden = v.length > 0; roving(v.filter(function (b) { return b.classList.contains('on'); })[0] || v[0]);
    });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === 'ArrowDown') { var f = shown()[0]; if (f) { e.preventDefault(); if (e.key === 'Enter') f.click(); else { roving(f); f.focus(); } } }
    });
    box.appendChild(rg); box.appendChild(q); box.appendChild(grid); box.appendChild(none);
    pick(farbe);
    roving(btns.filter(function (b) { return b.classList.contains('on'); })[0] || btns[0]);
  }
  function setIcon(e) {
    if (!S.cur) return;
    api('PATCH', '/api/notes/' + S.cur.id, { icon: e }).then(function () {
      S.cur.icon = e; var p = byId(S.cur.id); if (p) p.icon = e;
      showIcon(e);
      renderTree(); renderCrumbs(); setLocation();
    }).catch(function (err) { HK.toast(T('Icon nicht gespeichert: {err}', { err: err.message })); });
  }

  function movePage(parentId) {
    save().then(function () { return api('PATCH', '/api/notes/' + S.cur.id, { parent_id: parentId }); })
      .then(function () { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList(); })
      .then(function () { HK.toast(T('Verschoben.')); })
      .catch(function (err) { HK.toast(T('Nicht verschoben: {err}', { err: err.message })); });
  }
  // fix27 E4: eben aus einer Vorlage angelegte Eintraege (Antwort von duplicate: fresh, placeholder). Wird so ein Eintrag
  // ohne Aenderung geschlossen, ist er endgueltig weg - der Server prueft (nur wer anlegte, kurze Frist, unveraendert).
  // sessionStorage: der Peek-Rahmen (gleiche Herkunft) sieht dieselben Eintraege.
  function freshPut(d) {
    if (d && d.fresh) { try { sessionStorage.setItem('hk-fresh-' + d.id, JSON.stringify({ t: d.fresh, ph: d.placeholder || '' })); } catch (e) { /* ohne Speicher: Eintrag bleibt */ } }
    return d;
  }
  function freshGet(id) { try { return JSON.parse(sessionStorage.getItem('hk-fresh-' + id) || 'null'); } catch (e) { return null; } }
  function freshDrop(id) {
    var f = id && freshGet(id); if (!f) return Promise.resolve(false);
    try { sessionStorage.removeItem('hk-fresh-' + id); } catch (e) { /* egal */ }
    return api('POST', '/api/notes/' + id + '/discard', { fresh: f.t }).then(function () { return true; }, function () { return false; });
  }
  HK.freshDrop = freshDrop;
  // fix27 E2: eigene Startseite (Konto-Einstellung start_page) - "/" oeffnet sie, das Dashboard bleibt unter /dashboard
  if (!document.body.classList.contains('embed')) api('GET', '/api/account').then(function (a) { S.startPage = a.start_page || null; }).catch(function () {});
  function startItem(m, c) {
    if (remoteId(c.id) || c.template) return;
    var on = S.startPage === c.id;
    m.appendChild(HK.menuItem(on ? T('Startseite zurücksetzen') : T('Als Startseite festlegen'), function () {
      api('PATCH', '/api/account', { start_page: on ? null : c.id }).then(function () {
        S.startPage = on ? null : c.id;
        HK.toast(on ? T('Startseite zurückgesetzt – Saga startet wieder mit „Heute“.') : T('Startseite festgelegt – Saga startet jetzt mit dieser Seite.'));
      }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
    }, { ic: 'home', on: on }));
  }
  // UX-18/19: Seitenmenue nach Aufgaben gruppiert (wie Notion) - (1) Seite: Favorit, Link, Duplizieren, Verschieben;
  // (2) Darstellung (Untermenue); (3) Verlauf, Graph, KI; (4) Import/Export/Vorlage/Startseite; (5) Archiv/Papierkorb.
  // "Teilen …"/"Veröffentlichen …" und "Kommentare" nur, wenn ihr Knopf in der Kopfzeile fehlt (Peek bzw. keine offenen
  // Kommentare) - was nur hier erreichbar ist, bleibt.
  function linkItem(m) { m.appendChild(HK.menuItem(T('Link kopieren'), function () { copyLink(); }, { ic: 'link', kbd: isMac ? '⌘L' : T('Strg') + '+L', keys: isMac ? 'Meta+L' : 'Control+L' })); }
  function headVisible(id) { var b = $(id); return !!b && !b.hidden && !EMBED; }
  function check(it, on, radio) {                     // Haken/Auswahl auch fuer Screenreader
    it.setAttribute('role', radio ? 'menuitemradio' : 'menuitemcheckbox'); it.setAttribute('aria-checked', on ? 'true' : 'false'); return it;
  }
  // Untermenue "Darstellung": Breite, Schrift (mit sichtbarem Haken), kleiner Text; auf eigenen Seiten auch Titelbild, Sperre
  function appearanceItem(m, c, btn, own) {
    m.appendChild(HK.menuItem(T('Darstellung'), null, { ic: 'eye', sub: function (sm) {
      sm.appendChild(check(HK.menuItem(T('Volle Breite'), function () { setWide(!c.wide); }, { ic: 'width', on: !!c.wide }), !!c.wide));
      if (fontKnown(c)) {
        var cur = c.font === 'serif' || c.font === 'mono' ? c.font : 'default';
        var names = { 'default': T('Standard'), serif: T('Serif'), mono: T('Mono') };
        sm.appendChild(el('div', 'menu-sep'));
        sm.appendChild(HK.menuLabel(T('Schrift')));
        ['default', 'serif', 'mono'].forEach(function (f) {
          var it = HK.menuItem(names[f], function () { setDesign({ font: f }); }, { icon: f === cur ? 'i:check' : ' ' });
          it.classList.add('pf-item-' + f, 'mi-radio'); sm.appendChild(check(it, f === cur, true));
        });
        sm.appendChild(el('div', 'menu-sep'));
        sm.appendChild(check(HK.menuItem(T('Kleiner Text'), function () { setDesign({ small: !c.small }); }, { ic: 'type-small', on: !!c.small }), !!c.small));
      }
      if (!own) return;
      sm.appendChild(el('div', 'menu-sep'));
      // Bughunt D17: auf Touch-Geraeten steht "Titelbild" nicht mehr dauerhaft ueber dem Titel, sondern hier
      if (!c.cover && !c.locked) sm.appendChild(HK.menuItem(T('Titelbild'), function () { coverMenu(btn); }, { ic: 'image' }));
      sm.appendChild(check(HK.menuItem(c.locked ? T('Seite entsperren') : T('Seite sperren'), function () { setLocked(!c.locked); },
        { ic: c.locked ? 'unlock' : 'lock', on: !!c.locked }), !!c.locked));
    } }));
  }
  HK.reloadPage = function () { if (S.cur) openPage(S.cur.id); };     // 2.5: nach "Aus BookOrbit aktualisieren" (static/bookorbit.js)
  $('pg-more').addEventListener('click', function () {
    var btn = this; if (!S.cur) return;
    HK.openMenu(btn, function (m) {
      var c = S.cur, n = descendants(c.id).length;
      if (foreign()) { foreignMenu(m, c); return; }        // fremde Seite: nur, was die Rolle erlaubt
      // (1) Seite
      m.appendChild(HK.menuItem(c.pinned ? T('Von Favoriten lösen') : T('Zu Favoriten'), function () { setPinned(!c.pinned); }, { ic: 'star', on: !!c.pinned }));
      linkItem(m);
      if (!headVisible('pg-share')) {                                  // Peek: kein Teilen-Knopf in der Kopfzeile
        m.appendChild(HK.menuItem(T('Teilen …'), openShare, { ic: 'users', on: !!c.shared }));
        m.appendChild(HK.menuItem(T('Veröffentlichen …'), openPublish, { ic: 'globe', on: !!c.published }));
      }
      chatShareItem(m, c);                                             // 2.5: Seite in einen Chat teilen (static/chatdock.js)
      m.appendChild(HK.menuItem(T('Duplizieren'), duplicatePage, { ic: 'copy' }));
      m.appendChild(HK.menuItem(T('Unterseite hinzufügen'), function () { newPage(c.id); }, { ic: 'plus' }));
      m.appendChild(HK.menuItem(T('Verschieben nach'), null, { ic: 'move', subSearch: T('Seite suchen …'), sub: function (sm) {
        var blocked = descendants(c.id).concat([c.id]);
        if (c.parent_id) sm.appendChild(HK.menuItem(T('Oberste Ebene'), function () { moveFromMenu(c.id, null); }, { ic: 'home' }));
        S.pages.filter(function (p) { return blocked.indexOf(p.id) < 0 && p.id !== c.parent_id && p.kind !== 'database'; }).forEach(function (p) {
          sm.appendChild(HK.menuItem(label(p), function () { moveFromMenu(c.id, p.id); },
            { icon: ti(p.icon) || '📄', hint: ancestors(p.id).map(label).join(' / ') }));
        });
      } }));
      // (2) Darstellung
      m.appendChild(el('div', 'menu-sep'));
      appearanceItem(m, c, btn, true);
      // (3) Verlauf, Zusammenhang, KI
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(HK.menuItem(T('Versionsverlauf'), openVersions, { ic: 'history' }));
      if (window.HKGraph) HKGraph.menu(m);                           // static/graph.js: lokaler Graph dieser Seite
      if (!headVisible('pg-cm-btn')) m.appendChild(HK.menuItem(T('Kommentare'), function () { if (window.HKComments) HKComments.openAll(); },
        { ic: 'comment', hint: c.comments_resolved ? T('{n} erledigt', { n: c.comments_resolved }) : '' }));
      if (window.HKAI) HKAI.menu(m);                                 // static/ai.js (nur, wenn der Assistent an ist)
      // (4) Daten und Rolle der Seite
      m.appendChild(el('div', 'menu-sep'));
      if (HK.bookorbit && HK.bookorbit.isPage(c)) m.appendChild(HK.menuItem(T('Aus BookOrbit aktualisieren'), function () {     // 2.5: bookorbit2
        var id = c.id;
        save().then(function () { return HK.bookorbit.toPage({ page_id: id }, { open: false }); })
          .then(function (r) { if (r && (r.added || r.updated || r.chapters_added) && S.cur && S.cur.id === id) openPage(id); }).catch(function () {});
      }, { ic: 'refresh' }));
      if (c.kind !== 'database') m.appendChild(HK.menuItem(T('Importieren …'), function () { openImport({ parentId: c.id }); }, { ic: 'upload', hint: T('als Unterseiten') }));
      m.appendChild(HK.menuItem(T('Exportieren'), null, { ic: 'download', sub: function (sm) {
        sm.appendChild(HK.menuItem(T('Als Markdown (.md)'), function () { exportPage(false); }, { ic: 'file' }));
        if (n) sm.appendChild(HK.menuItem(T('Mit Unterseiten (.zip)'), function () { exportPage(true); }, { ic: 'file-zip', hint: nSub(n) }));
      } }));
      m.appendChild(HK.menuItem(c.template ? T('Keine Vorlage mehr') : T('Als Vorlage markieren'), function () { setTemplate(!c.template); }, { ic: 'template', on: !!c.template }));
      startItem(m, c);
      // (5) Weg damit
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(HK.menuItem(c.archived ? T('Aus dem Archiv holen') : T('Archivieren'), function () { setArchived(c.id, !c.archived); },
        { ic: 'archive', hint: !c.archived && n ? '+ ' + nSub(n) : '' }));
      m.appendChild(HK.menuItem(T('In den Papierkorb'), function () {
        var id = S.cur.id, name = label(S.cur), parent = S.cur.parent_id;
        // Wohin danach (Entscheidung des Maintainers): Unterseite -> Elternseite, sonst nach "Heute". "Rueckgaengig" ueberlebt den
        // Seitenwechsel ueber sessionStorage (common.js zeigt den Toast auf der naechsten Seite).
        save().then(function () { return api('DELETE', '/api/notes/' + id); }).then(function () {
          if (EMBED) {                     // im Peek: nicht zur uebergeordneten Seite springen - Peek schliessen (macht das Hauptfenster)
            S.cur = null; window.parent.postMessage({ hk: 'peek-deleted', id: id, name: name }, location.origin); return;
          }
          S.cur = null; $('page').hidden = true; setLocation(); history.replaceState(null, '', location.pathname);
          if (!(parent && byId(parent))) {
            try { sessionStorage.setItem('hk-del-undo', JSON.stringify({ id: id, name: name, t: Date.now() })); } catch (e) { /* ohne Speicher: kein Rueckgaengig */ }
            HK.go('/dashboard'); return;
          }
          HK.toast(T('„{name}“ in den Papierkorb verschoben', { name: name }), T('Rückgängig'), function () {
            api('POST', '/api/trash/' + id + '/restore').then(loadList).then(function () { return openPage(id); })
              .catch(function (err) { HK.toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
          });
          return loadList().then(function () { return openPage(parent); });
        }).catch(function (err) { HK.toast(T('Nicht gelöscht: {err}', { err: err.message })); });
      }, { ic: 'trash', danger: true, hint: n ? '+ ' + nSub(n) : '' }));
    });
  });

  // Seitenmenue auf einer fremden Seite: Breite/Unterseite/Verschieben/Versionen nur mit 'Bearbeiten'; Link, Kommentare
  // und Export fuer alle. Seiten anderer Saga-Server (2.3): je nach dem, was ihr Server kann (remCap)
  function foreignMenu(m, c) {
    m.appendChild(HK.menuLabel(T('Geteilt von {name} · {role}', { name: (c.owner || {}).name || '', role: ROLE_YOU[role()] || '' })));
    var rem = remoteId(c.id);
    startItem(m, c);
    if (canEdit()) {
      if (remCap(c, 'db')) appearanceItem(m, c, null, false);
      if (remCap(c, 'subpages')) {
        m.appendChild(HK.menuItem(T('Unterseite hinzufügen'), function () { newPage(c.id); }, { ic: 'plus' }));
        var cand = sharedMoveTargets(c);
        if (cand.length) m.appendChild(HK.menuItem(T('Verschieben nach'), null, { ic: 'move', subSearch: T('Seite suchen …'), sub: function (sm) {
          cand.forEach(function (p) {
            sm.appendChild(HK.menuItem(label(p), function () { moveFromMenu(c.id, p.id); }, { icon: ti(p.icon) || '📄', hint: ancestors(p.id).map(label).join(' / ') }));
          });
          sm.appendChild(el('div', 'menu-hint', T('Nur innerhalb des geteilten Bereichs mit denselben Freigaben.')));
        } }));
      }
      if (remCap(c, 'versions')) m.appendChild(HK.menuItem(T('Versionsverlauf'), openVersions, { ic: 'history' }));
    }
    m.appendChild(HK.menuItem(T('Kommentare'), function () { if (window.HKComments) HKComments.openAll(); },
      { ic: 'comment', hint: c.comments_resolved ? T('{n} erledigt', { n: c.comments_resolved }) : '' }));
    linkItem(m);
    if (!rem) chatShareItem(m, c);                     // Seitenverweise im Chat gibt es nur fuer Seiten dieses Servers
    if (window.HKGraph && !rem) HKGraph.menu(m);       // Graph kennt nur Seiten dieses Servers
    if (window.HKAI && !rem) HKAI.menu(m);            // KI nur fuer Seiten dieses Servers (andere Instanz: 404, BUG-052)
    var n = descendants(c.id).length || S.shared.filter(function (p) { return p.parent_id === c.id; }).length;
    if (remCap(c, 'export')) m.appendChild(HK.menuItem(T('Exportieren'), null, { ic: 'download', sub: function (sm) {
      sm.appendChild(HK.menuItem(T('Als Markdown (.md)'), function () { exportPage(false); }, { ic: 'file' }));
      if (n) sm.appendChild(HK.menuItem(T('Mit Unterseiten (.zip)'), function () { exportPage(true); }, { ic: 'file-zip' }));
    } }));
    m.appendChild(el('div', 'menu-hint', rem && !remCap(c, 'db') ? T('Diese Seite liegt auf {host}. Hier kannst du sie lesen, kommentieren und – mit Bearbeiten – Titel und Inhalt ändern.', { host: (c.remote || {}).host || '' })
                                             : rem ? T('Diese Seite liegt auf {host}. Löschen und Freigaben verwaltet der Eigentümer.', { host: (c.remote || {}).host || '' })
                                             : T('Löschen und Freigaben verwaltet der Eigentümer.')));
  }
  // Verschieben fuer Bearbeiter (2.3): Ziele im selben geteilten Baum (gleicher Eigentuemer, gleicher Server), keine
  // Datenbanken, nicht unter sich selbst - ob die Freigaben gleich sind, prueft der Server (sonst 403 mit Hinweis)
  function sharedMoveTargets(c) {
    var blocked = descendants(c.id).concat([c.id, c.parent_id]), ou = (c.owner || {}).username, host = (c.remote || {}).host;
    return S.shared.filter(function (p) {
      return blocked.indexOf(p.id) < 0 && p.kind !== 'database' && p.role === 'edit' && (p.owner || {}).username === ou
        && ((p.remote || {}).host || null) === (host || null) && remoteId(p.id) === remoteId(c.id);
    });
  }

  function setFull(on) {
    $('pages').classList.toggle('pg-full', on);
    document.body.classList.toggle('pg-full-open', on);
    $('pg-full').setAttribute('aria-pressed', on ? 'true' : 'false');
    $('pg-full').title = on ? T('Vollbild beenden (Esc)') : T('Vollbild');
  }
  $('pg-full').addEventListener('click', function () { setFull(!$('pages').classList.contains('pg-full')); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('pages').classList.contains('pg-full') && !document.querySelector('.menu:not([hidden])')
        && !document.querySelector('.ce-popover--opened')) { setFull(false); }
  });

  // --- Suche ----------------------------------------------------------------
  var qT = null;
  $('pg-search').addEventListener('input', function () {
    var q = this.value.trim(); clearTimeout(qT);
    if (!q) { $('pg-results').hidden = true; $('pg-tree').hidden = false; renderFiltered(); return; }
    qT = setTimeout(function () {
      api('POST', '/api/notes/search', { q: q }).then(function (hits) {
        var ul = $('pg-results'); ul.textContent = ''; ul.hidden = false; $('pg-tree').hidden = true;
        if (!hits.length) { ul.appendChild(el('li', 'pg-noresult', T('Nichts gefunden.'))); return; }
        hits.forEach(function (h) {
          var b = el('button', 'pg-hit'); b.type = 'button';
          b.appendChild(el('span', 'pg-hit-t', (ti(h.icon) || '📄') + ' ' + label(h)));
          if (h.owner && !h.owner.me) b.appendChild(el('span', 'pg-hit-o', T('Geteilt von {name}', { name: h.owner.name })));
          if (h.archived) b.appendChild(el('span', 'pg-hit-o', T('Archiviert')));       // 3158: Treffer per "id:<zahl>"
          if (h.snippet) b.appendChild(el('span', 'pg-hit-s', h.snippet));
          b.addEventListener('click', function () { $('pg-search').value = ''; ul.hidden = true; $('pg-tree').hidden = false; openPage(h.id); });
          var li = el('li'); li.appendChild(b); ul.appendChild(li);
        });
      }).catch(function () {});
    }, 250);
  });

  $('pg-new').addEventListener('click', function () { newPageMenu(this, null); });
  $('pg-empty-new').addEventListener('click', function () { newPageMenu(this, null); });
  if ($('pg-empty-gal')) $('pg-empty-gal').addEventListener('click', function () { openGallery(null); });
  window.addEventListener('pagehide', function () { save(); checkpoint('leave'); });
  document.addEventListener('visibilitychange', function () { if (document.hidden) { save(); checkpoint('leave'); } });
  // Neu laden / andere Adresse kurz nach dem Tippen (BUG-012): schon bei beforeunload speichern - HK.api schickt es dann mit
  // keepalive, die Anfrage ueberlebt das Entladen. Laeuft gerade noch ein Speichern (die naechste Anfrage muss darauf warten)
  // oder ist der Inhalt zu gross fuer keepalive, fragt der Browser vor dem Verlassen nach.
  window.addEventListener('beforeunload', function (e) {
    // beim Sperren (423) abgelehnte Eingabe: Speichern geht nicht (gesperrt) - vor dem Verlassen nachfragen statt still verwerfen
    if (S.cur && S.held === S.cur.id && S.cur.locked && (S.dirtyBody || S.dirtyTitle) && !S.conflict && !S.lost) { e.preventDefault(); e.returnValue = ''; return; }
    // Bug 2155 (Pruefung): waehrend applyDoc fremde Bloecke einarbeitet, wartet save() darauf (S.applyP) - die Anfrage ginge
    // erst nach dem Entladen raus; waehrenddessen Getipptes steht nur in S.typed. Dann ebenfalls nachfragen.
    var applying = !!S.applyP;
    if (!S.cur || S.conflict || S.lost || readOnly() || (!S.dirtyBody && !S.dirtyTitle && !(applying && S.typed))) return;
    var busy = (S.inflight || 0) > 0 || applying;
    save();
    var txt = $('pg-editor').textContent, big = (window.TextEncoder ? new TextEncoder().encode(txt).length : txt.length * 3) > 40000;   // Bytes (CJK/Emoji)
    // offline geht das Speichern nicht durch - der (still gestellte) Status zeigt es nicht mehr dauerhaft: nachfragen
    if (busy || big || navigator.onLine === false) { e.preventDefault(); e.returnValue = ''; }
  });


  // --- Tags -----------------------------------------------------------------
  S.tagFilter = null;
  function allTags() {
    var m = {};
    S.pages.forEach(function (p) { tagsOf(p).forEach(function (t) { var k = t.toLowerCase(); (m[k] = m[k] || { name: t, n: 0 }).n++; }); });
    return Object.keys(m).map(function (k) { return m[k]; }).sort(function (a, b) { return b.n - a.n || a.name.localeCompare(b.name, HK.locale); });
  }
  function renderTagBar() {
    var bar = $('pg-tagbar'); bar.textContent = '';
    var tags = allTags(); bar.hidden = !tags.length;
    tags.forEach(function (t) {
      var on = S.tagFilter && S.tagFilter.toLowerCase() === t.name.toLowerCase();
      var b = el('button', 'pg-tag' + (on ? ' on' : ''), '#' + t.name); b.type = 'button';
      b.appendChild(el('span', 'pg-tag-n', String(t.n)));
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.addEventListener('click', function () { S.tagFilter = on ? null : t.name; renderTagBar(); renderFiltered(); });
      bar.appendChild(b);
    });
    var dl = $('pg-tag-list'); dl.textContent = '';
    tags.forEach(function (t) { var o = document.createElement('option'); o.value = t.name; dl.appendChild(o); });
  }
  function renderFiltered() {   // Tag-Filter: flache Liste statt Baum
    if ($('pg-search').value.trim()) return;           // Suche hat Vorrang
    var ul = $('pg-results');
    if (!S.tagFilter) { ul.hidden = true; $('pg-tree').hidden = false; return; }
    var f = S.tagFilter.toLowerCase();
    var hits = S.pages.filter(function (p) { return tagsOf(p).some(function (t) { return t.toLowerCase() === f; }); });
    ul.textContent = ''; ul.hidden = false; $('pg-tree').hidden = true;
    hits.forEach(function (h) {
      var b = el('button', 'pg-hit'); b.type = 'button';
      b.appendChild(el('span', 'pg-hit-t', (ti(h.icon) || '📄') + ' ' + label(h)));
      b.addEventListener('click', function () { openPage(h.id); });
      var li = el('li'); li.appendChild(b); ul.appendChild(li);
    });
  }
  function renderTags() {
    var box = $('pg-tags'); box.textContent = '';
    if (!S.cur) return;
    tagsOf(S.cur).forEach(function (t) {
      var c = el('span', 'tag', '#' + t);
      if (!roRole()) {
        var x = el('button', null, '×'); x.type = 'button'; x.setAttribute('aria-label', T('Tag {tag} entfernen', { tag: t }));
        x.addEventListener('click', function () { setTags(tagsOf(S.cur).filter(function (y) { return y !== t; })); });
        c.appendChild(x);
      }
      box.appendChild(c);
    });
    if (roRole()) return;
    var add = el('button', 'tag-add', T('+ Tag')); add.type = 'button';
    add.addEventListener('click', function () {
      var inp = el('input', 'tag-input'); inp.type = 'text'; inp.maxLength = 30; inp.placeholder = T('Tag …');
      inp.setAttribute('list', 'pg-tag-list'); inp.setAttribute('aria-label', T('Neuer Tag'));
      add.replaceWith(inp); inp.focus();
      var done = false;
      function finish(ok) {
        if (done) return; done = true;
        var v = inp.value.trim().replace(/^#/, '');
        if (ok && v) setTags(tagsOf(S.cur).concat([v])); else renderTags();
      }
      inp.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); finish(true); }
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
      });
      inp.addEventListener('blur', function () { finish(true); });
    });
    box.appendChild(add);
  }
  function setTags(tags) {
    if (!S.cur) return;
    if (readOnly()) { lockHint(); renderTags(); return; }      // gesperrt: Server lehnt Tags mit 423 ab (Bug 2124)
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, { tags: tags }).then(function () {
      return api('GET', '/api/notes/' + id);       // Server normalisiert (Dubletten, #, Leerzeichen)
    }).then(function (n) {
      if (S.cur && S.cur.id === id) S.cur.tags = n.tags;
      var p = byId(id); if (p) p.tags = n.tags;
      renderTags(); renderTagBar(); renderFiltered();
    }).catch(function (err) { HK.toast(T('Tags nicht gespeichert: {err}', { err: err.message })); renderTags(); });
  }

  // --- Verweise auf Seiten und Dienste ---------------------------------------
  S.services = [];
  var NOTE_HREF = /^\/notes#(-?[1-9][0-9]{0,17})$/;          // negativ: Seite einer anderen Saga-Instanz
  function normUrl(u) { return String(u || '').replace(/\/+$/, ''); }
  function serviceFor(href) { var n = normUrl(href); return S.services.find(function (s) { return normUrl(s.url) === n; }) || null; }

  // Nach dem Laden: Verweise als Marken darstellen, Seitentitel aktualisieren, tote Ziele markieren
  function decorateLinks(root) {
    [].forEach.call((root || $('pg-editor')).querySelectorAll('a[href]'), function (a) {
      if (a.classList.contains('tsrc-badge')) return;      // 2.5 (Paket 7): Badge einer Aufgabenquelle zeigt die Datenbank, nicht die Zeile
      var m = (a.getAttribute('href') || '').match(NOTE_HREF);
      if (m) {
        var p = byId(+m[1]), na = !p && foreign();          // fremde Seite: Ziel nicht freigegeben -> Titel nicht zeigen
        a.classList.add('note-link');
        a.classList.toggle('broken', !p && !na);
        a.classList.toggle('noaccess', na);
        if (na) { a.dataset.na = T('Seite ohne Zugriff'); a.setAttribute('aria-label', a.dataset.na); } else { delete a.dataset.na; a.removeAttribute('aria-label'); }
        a.title = p ? T('Zur Seite {name}', { name: label(p) }) : na ? T('Seite ohne Zugriff') : T('Seite nicht gefunden');
        if (p) a.textContent = (ti(p.icon) ? ti(p.icon) + ' ' : '') + label(p);
      } else if (serviceFor(a.getAttribute('href'))) {
        a.classList.add('svc-link'); a.title = T('Dienst öffnen');
      }
    });
  }

  // Klick auf Verweise im Editor (2.5, wie Notion): Seitenverweise oeffnen die Seite, alle anderen Links einen neuen Tab -
  // schon mit einfachem Klick. Bearbeiten: Link markieren (Ziehen/Doppelklick -> Formatleiste) oder Alt/Shift-Klick setzt
  // nur den Cursor. Nach dem Ziehen (Auswahl nicht leer) oeffnet nichts.
  var linkTimer = 0;
  function linkClick(e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || e.button !== 0) return;
    var href = a.getAttribute('href'), m = href.match(NOTE_HREF), mod = e.ctrlKey || e.metaKey;
    if (!m && !/^(https?:|mailto:|tel:|\/(?!\/))/i.test(href)) return;   // nur unbedenkliche Ziele (Bereiniger filtert ohnehin)
    if (e.detail > 1) { clearTimeout(linkTimer); return; }               // Doppelklick markiert ein Wort - nichts oeffnen
    if (!mod && (e.altKey || e.shiftKey)) return;
    var sel = window.getSelection(); if (!mod && sel && sel.rangeCount && !sel.isCollapsed) return;
    e.preventDefault();
    function go() {
      if (m) {
        if (!byId(+m[1])) { HK.toast(foreign() ? T('Seite ohne Zugriff') : T('Diese Seite gibt es nicht mehr.')); return; }
        if (mod) window.open('/notes#' + m[1], '_blank', 'noopener'); else location.hash = '#' + m[1];
      } else window.open(href, '_blank', 'noopener');
    }
    clearTimeout(linkTimer);
    if (mod) go(); else linkTimer = setTimeout(go, 260);                // kurz warten: wird es ein Doppelklick?
  }
  $('pg-editor').addEventListener('click', linkClick, true);

  // Klick in die Flaeche unter dem letzten Block (Web-Runde 2, M2): Cursor in den letzten Block, wenn er ein leerer Absatz
  // ist, sonst neuen Absatz darunter - Getipptes geht sonst ins Leere
  $('pg-editor').closest('article').addEventListener('mouseup', function (e) {
    var ed = S.editor;
    if (!ed || !ed.blocks || e.button !== 0 || document.body.classList.contains('pg-locked') || $('pg-editor').hidden) return;
    if (e.target.closest('.ce-block, .ce-toolbar, .ce-popover, .ce-inline-toolbar, input, textarea, button, a, select, .backlinks, .db, .props, .page-head')) return;
    var sel = window.getSelection();
    if (sel && sel.rangeCount && !sel.isCollapsed) return;
    var blocks = $('pg-editor').querySelectorAll('.codex-editor__redactor > .ce-block');
    var last = blocks[blocks.length - 1];
    if (!last || e.clientY < last.getBoundingClientRect().bottom) return;
    var ae = document.activeElement;
    if (ae && ae.isContentEditable && $('pg-editor').contains(ae)) return;     // Editor.js hat den Cursor schon gesetzt
    var n = ed.blocks.getBlocksCount(), b = ed.blocks.getBlockByIndex(n - 1);
    try {
      if (b && b.name === 'paragraph' && b.isEmpty) ed.caret.setToBlock(n - 1, 'end');
      else { ed.blocks.insert('paragraph', {}, {}, n, true); ed.caret.setToBlock(n, 'start'); }
    } catch (err) { /* Editor gerade im Umbau */ }
  });

  // "[[" oeffnet die Auswahl
  var pick = { range: null, items: [], idx: 0 };
  // a) "/"-Menue -> "Verweis": Editor.js-Blockwerkzeug, das sich sofort in einen Absatz
  //    verwandelt und dort die Auswahl oeffnet (der Verweis landet im Absatz, nicht als eigener Block)
  function RefTool() {}
  RefTool.toolbox = { title: T('Verweis'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></svg>' };
  RefTool.prototype.render = function () {
    var d = el('div', 'ce-paragraph cdx-block');
    if (!S.loading) setTimeout(function () { refFromToolbox(d); }, 0);
    return d;
  };
  RefTool.prototype.save = function () { return { text: '' }; };
  function refFromToolbox(marker) {
    var ed = S.editor, idx = -1;
    for (var i = 0; i < ed.blocks.getBlocksCount(); i++) { if (ed.blocks.getBlockByIndex(i).holder.contains(marker)) { idx = i; break; } }
    if (idx < 0) return;
    ed.blocks.insert('paragraph', { text: '' }, undefined, idx, true, true);   // Werkzeug-Block -> leerer Absatz
    ed.caret.setToBlock(idx, 'start');
    var p = ed.blocks.getBlockByIndex(idx).holder.querySelector('.ce-paragraph');
    var r = document.createRange(); r.selectNodeContents(p); r.collapse(true);
    pick.range = r;
    openPicker(p.getBoundingClientRect());
  }

  // b) Rechtsklick im Text -> kleines Menue "Verweis einfuegen …" an der geklickten Stelle.
  //    Shift + Rechtsklick zeigt das normale Browser-Menue (Rechtschreibung, Kopieren …).
  function rangeAt(x, y) {
    if (document.caretRangeFromPoint) return document.caretRangeFromPoint(x, y);
    var pos = document.caretPositionFromPoint && document.caretPositionFromPoint(x, y);
    if (!pos) return null;
    var r = document.createRange(); r.setStart(pos.offsetNode, pos.offset); r.collapse(true); return r;
  }
  var ctxAnchor = el('div', 'ctx-anchor'); document.body.appendChild(ctxAnchor);
  $('pg-editor').addEventListener('contextmenu', function (e) {
    if (TIPTAP || e.shiftKey || S.loading) return;          // Tiptap: eigenes Kontextmenue (pm-editor.js, K.picker)
    var editable = e.target.closest && e.target.closest('[contenteditable="true"]');
    if (!editable || !$('pg-editor').contains(editable)) return;            // nur im Fliesstext, nicht im Code-Block o. Ae.
    e.preventDefault();
    var sel = window.getSelection(), r = null;
    if (sel.rangeCount && !sel.isCollapsed && editable.contains(sel.anchorNode)) r = sel.getRangeAt(0).cloneRange();   // Markierung ersetzen
    else r = rangeAt(e.clientX, e.clientY);
    if (!r || !editable.contains(r.startContainer)) { r = document.createRange(); r.selectNodeContents(editable); r.collapse(false); }
    pick.range = r;
    ctxAnchor.style.left = e.clientX + 'px'; ctxAnchor.style.top = e.clientY + 'px';
    HK.openMenu(ctxAnchor, function (m) {
      m.appendChild(HK.menuItem(r.collapsed ? T('Verweis einfügen …') : T('Markierung durch Verweis ersetzen …'), function () {
        openPicker({ left: e.clientX, right: e.clientX, top: e.clientY, bottom: e.clientY });
      }));
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(el('div', 'menu-hint', T('Browser-Menü: Shift + Rechtsklick')));
    });
  });

  // --- Bilder kopieren / ausschneiden / einfuegen (2.1) ----------------------------------------------------------
  // Editor.js kennt keine Auswahl EINES Bildblocks: Klick aufs Bild markierte nichts, Strg/⌘+C kopierte leer (nur
  // ⌘A ⌘A bzw. Ziehen ueber mehrere Bloecke ging). Jetzt: Klick aufs Bild markiert den Block; Strg/⌘+C bzw. +X legt
  // ihn in die Zwischenablage - als Editor.js-Block (Bildunterschrift/Optionen bleiben), als HTML (<img> mit dem Block
  // in data-saga-block) und, wo der Browser es erlaubt (Async Clipboard), zusaetzlich als image/png fuer andere
  // Programme. Einfuegen in Saga (gleiche/andere Seite, anderer Tab): Dateiverweise /files/<id> laufen ueber
  // /api/files/copy - gleiche Referenz, wenn die Zielseite demselben Konto gehoert, sonst eine Kopie fuer den
  // Eigentuemer der Zielseite (Rechte: Quelle sehen, Ziel bearbeiten). Gilt auch fuer per ⌘A kopierte Bloecke.
  var picked = null;                                     // {blk: .ce-block, ed, data}
  var FILE_REF = /\/files\/[0-9a-f]{24}/g;
  function edOf(node) {
    var best = null;
    (S.eds || []).forEach(function (x) { if (x.ed && x.holder.isConnected && x.holder.contains(node) && (!best || best.holder.contains(x.holder))) best = x; });
    return best ? best.ed : S.editor;
  }
  function unpick() { if (picked && picked.blk) picked.blk.classList.remove('pg-picked'); picked = null; }
  function imgData(blk) {                                // Fallback aus dem DOM, falls block.save() noch laeuft
    var im = blk.querySelector('.image-tool__image-picture'), cap = blk.querySelector('.image-tool__caption'), tool = blk.querySelector('.image-tool');
    var u = im ? String(im.getAttribute('src') || '') : '';
    try { var x = new URL(u, location.href); if (x.origin === location.origin) u = x.pathname; } catch (e) { /* lassen */ }
    var has = function (c) { return !!(tool && tool.classList.contains('image-tool--' + c)); };
    return { file: { url: u }, caption: cap ? cap.innerHTML : '', withBorder: has('withBorder'), withBackground: has('withBackground'), stretched: has('stretched') };
  }
  document.addEventListener('mousedown', function (e) {
    if (TIPTAP) return;                                  // Tiptap: Bildauswahl/Kopieren in static/pm-tools-medien.js
    var t = e.target, box = $('pg-editor');
    var im = t && t.closest && t.closest('.image-tool__image');
    if (!im || !box || !box.contains(im)) { if (picked && !(t && t.closest && t.closest('.menu, .ce-popover'))) unpick(); return; }
    var blk = im.closest('.ce-block'), ed = edOf(blk);
    if (!blk || !ed) return;
    unpick();
    picked = { blk: blk, ed: ed, data: null };
    blk.classList.add('pg-picked');
    var b = blk.dataset.id && ed.blocks.getById ? ed.blocks.getById(blk.dataset.id) : null;
    var me = picked;
    if (b && b.save) b.save().then(function (s) { if (picked === me && s && s.data) me.data = s.data; }).catch(function () {});
  }, true);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && picked) unpick(); });
  function pickedBlock() { return picked && picked.blk.isConnected ? picked : (unpick(), null); }
  function clipHtml(data) {
    var u = data.file && data.file.url ? data.file.url : '', abs = /^\//.test(u) ? location.origin + u : u;
    var cap = el('div'); cap.innerHTML = data.caption || '';
    var img = el('img'); img.src = abs; img.alt = cap.textContent.trim();
    img.setAttribute('data-saga-block', JSON.stringify([{ tool: 'image', data: data }]));
    return { html: img.outerHTML, text: abs };
  }
  function pngOf(url) {                                    // fuer andere Programme: Chrome/Safari nehmen nur image/png
    return fetch(url + (/^\/files\//.test(url) ? '?w=2000' : ''), { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.blob(); })
      .then(function (b) {
        if (b.type === 'image/png') return b;
        return createImageBitmap(b).then(function (bm) {
          var cv = document.createElement('canvas'); cv.width = bm.width; cv.height = bm.height; cv.getContext('2d').drawImage(bm, 0, 0);
          return new Promise(function (res, rej) { cv.toBlob(function (o) { if (o) res(o); else rej(new Error('png')); }, 'image/png'); });
        });
      });
  }
  // Bild fuer die Zwischenablage (auch Tiptap, static/pm-tools-medien.js): Text, HTML mit data-saga-block, Saga-Block und
  // - wo der Browser es erlaubt - zusaetzlich image/png fuer andere Programme
  function clipImage(dt, data) {
    var c = clipHtml(data);
    dt.setData('text/plain', c.text); dt.setData('text/html', c.html);
    dt.setData('application/x-editor-js', JSON.stringify([{ tool: 'image', data: data }]));
    if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
      try {
        var item = new ClipboardItem({ 'image/png': pngOf(data.file.url), 'text/html': new Blob([c.html], { type: 'text/html' }),
                                       'text/plain': new Blob([c.text], { type: 'text/plain' }) });
        navigator.clipboard.write([item]).catch(function () { /* nicht erlaubt: Text/HTML/Block von oben bleiben */ });
      } catch (err) { /* aeltere Browser */ }
    }
  }
  function onClip(e) {
    if (TIPTAP) return;
    var p = pickedBlock(); if (!p) return;
    var a = document.activeElement;
    if (a && a !== document.body && (a.isContentEditable || /^(INPUT|TEXTAREA)$/.test(a.tagName)) && !p.blk.contains(a)) return;   // Text woanders markiert
    var data = p.data || imgData(p.blk);
    if (!data.file || !data.file.url) return;
    e.preventDefault(); e.stopImmediatePropagation();
    clipImage(e.clipboardData, data);
    if (e.type === 'cut' && !readOnly()) {
      var i = p.ed.blocks.getBlockIndex ? p.ed.blocks.getBlockIndex(p.blk.dataset.id) : -1;
      unpick();
      if (i >= 0) { p.ed.blocks.delete(i); S.dirtyBody = true; schedule(); }
    }
    HK.toast(e.type === 'cut' ? T('Bild ausgeschnitten') : T('Bild kopiert'));
  }
  document.addEventListener('copy', onClip, true);
  document.addEventListener('cut', onClip, true);
  // Einfuegen: Bloecke mit Dateiverweisen selbst einfuegen (Verweise ueber den Server pruefen/kopieren), Rest wie bisher
  function clipBlocks(dt) {
    var x = dt.getData('application/x-editor-js'), out = null;
    if (x) { try { out = JSON.parse(x); } catch (e) { out = null; } }
    if (!out) {
      var h = dt.getData('text/html');
      if (h && h.indexOf('data-saga-block') >= 0) {
        var n = new DOMParser().parseFromString(h, 'text/html').querySelector('[data-saga-block]');
        try { out = n ? JSON.parse(n.getAttribute('data-saga-block')) : null; } catch (e) { out = null; }
      }
    }
    if (!Array.isArray(out) || !out.length || !out.every(function (b) { return b && typeof b.tool === 'string' && b.data && typeof b.data === 'object'; })) return null;
    return JSON.stringify(out).match(FILE_REF) ? out : null;          // ohne Dateiverweise: Editor.js wie gewohnt
  }
  // Bloecke aus der Zwischenablage gehen an ed.blocks.insert, und das bereinigt NICHTS (anders als das Einfuegen durch
  // Editor.js selbst). Deshalb vorher: nur Block-Werkzeuge, die der Ziel-Editor kennt (Spalten in Spalten/Ausklappbar
  // werden aufgeloest wie beim Speichern), Inline-HTML nach derselben Positivliste wie der Server (saga/pages.py,
  // _Sanitizer), Adressen nur relativ/http(s)/mailto, verschachtelte Bloecke (Ausklappbar, Spalten) ebenso.
  var CLIP_INLINE_ONLY = { inlineCode: 1, marker: 1, hkdate: 1, hkcomment: 1, hkstyle: 1, hkdup: 1, hklink: 1, hkcolor: 1, hkmath: 1, hkmove: 1, hksync: 1 };
  var CLIP_TAGS = { b: 1, strong: 1, i: 1, em: 1, u: 1, s: 1, mark: 1, code: 1, a: 1, br: 1, time: 1, span: 1 };
  // 2.5 (P6-1): Inline-Farben (span.hk-c-*, mark.hk-bg-*) und Inline-Mathe wie der Server; span ohne Farbe faellt weg
  var CLIP_PAL = ['gray', 'brown', 'orange', 'yellow', 'green', 'blue', 'purple', 'pink', 'red'];      // wie COLORS (weiter unten)
  var CLIP_CLASSES = { mark: ['cdx-marker'].concat(CLIP_PAL.map(function (c) { return 'hk-bg-' + c; })), code: ['inline-code', 'hk-math'],
                       time: ['hk-date', 'hk-remind'], span: ['hk-mention'].concat(CLIP_PAL.map(function (c) { return 'hk-c-' + c; })) };
  var CLIP_MENTION_U = /^(~[a-z2-7]{16}|@[a-z0-9~][a-z0-9_~-]{1,31}@[a-z0-9.:-]{1,260})$/;     // wie saga/pages.py _MENTION_U
  var CLIP_DROP = /^(script|style|template|iframe|frame|frameset|object|embed|noscript|svg|math|textarea|select|button|form|title|head|link|meta)$/;
  var CLIP_URL_KEYS = { url: 1, href: 1, link: 1, source: 1, embed: 1, src: 1 };
  var CLIP_FILE = /^\/files\/[0-9a-f]{24}$|^\/api\/fed\/files\/-[1-9][0-9]{0,18}\/[0-9a-f]{24}$/;
  function clipEsc(v) { return String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
  function clipInline(s) {
    if (s.indexOf('<') < 0 && s.indexOf('&') < 0) return s;
    var doc = new DOMParser().parseFromString('<!doctype html><body>' + s, 'text/html'), out = [];   // inertes Dokument
    (function walk(n, inA) {
      [].forEach.call(n.childNodes, function (c) {
        if (c.nodeType === 3) { out.push(clipEsc(c.nodeValue).replace(/&quot;/g, '"')); return; }
        if (c.nodeType !== 1) return;
        var tg = c.tagName.toLowerCase(), keep = '';
        if (CLIP_DROP.test(tg)) return;
        if (!CLIP_TAGS[tg] || (tg === 'a' && inA)) { walk(c, inA); return; }
        if (tg === 'br') { out.push('<br>'); return; }
        if (tg === 'a') {
          var h = (c.getAttribute('href') || '').trim();
          if (/^\/notes#[1-9][0-9]{0,17}$/.test(h)) keep = ' href="' + h + '"';
          else if (/^(https?:|mailto:)/i.test(h)) keep = ' href="' + clipEsc(h) + '" target="_blank" rel="noopener noreferrer"';
          else { walk(c, inA); return; }
        }
        if (tg === 'time') {
          var dt = (c.getAttribute('datetime') || '').trim();
          if (!/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$/.test(dt)) { walk(c, inA); return; }
          keep = ' datetime="' + dt + '"';
        }
        var cls = (c.getAttribute('class') || '').split(/\s+/).filter(function (x) { return (CLIP_CLASSES[tg] || []).indexOf(x) >= 0; }).slice(0, 1);
        if (tg === 'span' && !cls.length) { walk(c, inA); return; }          // span nur mit Farbe (Erwaehnungen: P6-5)
        if (tg === 'span' && cls[0] === 'hk-mention') {                      // Erwaehnung: nur mit gueltiger Kennung
          var mu = (c.getAttribute('data-u') || '').trim();
          if (!CLIP_MENTION_U.test(mu)) { walk(c, inA); return; }
          keep = ' data-u="' + mu + '"';
        }
        if (cls.length) keep += ' class="' + cls.join(' ') + '"';
        out.push('<' + tg + keep + '>'); walk(c, inA || tg === 'a'); out.push('</' + tg + '>');
      });
    })(doc.body, false);
    return out.join('');
  }
  function clipVal(v, key, depth) {
    if (depth > 40) return null;
    if (typeof v === 'string') {
      if (key === 'code' || key === 'tex') return v;                     // Code/Formel sind Klartext (wie der Server)
      if (CLIP_URL_KEYS[key]) { var u = v.trim(); return /^(\/(?!\/)|https?:\/\/|mailto:)/i.test(u) ? u : ''; }
      return clipInline(v);
    }
    if (Array.isArray(v)) return v.slice(0, 2000).map(function (x) { return clipVal(x, key, depth + 1); });
    if (v && typeof v === 'object') {
      var o = {};
      Object.keys(v).forEach(function (k) { if (k !== '__proto__' && k !== 'constructor' && k !== 'prototype') o[k] = clipVal(v[k], k, depth + 1); });
      // 2.5 (Sicherheit): Datei/Vorschaubild nur aus Saga (/files/<id>, Proxy) - der Browser laedt sie sofort mit der Sitzung
      if (key === 'file' && o.url != null && !CLIP_FILE.test(String(o.url))) o.url = '';
      if (key === 'render' && ((o.png != null && !CLIP_FILE.test(String(o.png))) || (o.svg != null && !CLIP_FILE.test(String(o.svg))))) return null;
      return o;
    }
    return (typeof v === 'number' && isFinite(v)) || typeof v === 'boolean' || v === null ? v : null;
  }
  function toolsOf(ed) {
    if (ed === S.editor) return S.tools || {};
    var x = (S.eds || []).filter(function (e) { return e.ed === ed; })[0];
    return (x && x.tools) || nestedTools();
  }
  function cleanClip(list, tools, depth) {                // [{tool|type, data}] -> [{tool, data}] (nur Bekanntes, bereinigt)
    depth = depth || 0;
    var out = [];
    if (!Array.isArray(list) || depth > 3) return out;
    list.slice(0, 500).forEach(function (b) {
      if (!b || typeof b !== 'object') return;
      var name = typeof b.tool === 'string' ? b.tool : b.type, d = b.data;
      if (typeof name !== 'string' || !d || typeof d !== 'object' || Array.isArray(d)) return;
      if (CLIP_INLINE_ONLY[name] || (name !== 'paragraph' && !Object.prototype.hasOwnProperty.call(tools, name))) {   // Absatz: Editor.js-Standard
        if (name === 'columns' && Array.isArray(d.cols)) {            // Spalten in Spalte/Ausklappbar: Inhalt aufloesen
          d.cols.forEach(function (c) { out.push.apply(out, cleanClip(c && c.blocks, tools, depth + 1)); });
        }
        return;
      }
      var data = clipVal(d, null, 0), inner = nestedTools();
      if (name === 'toggle') data.blocks = cleanClip(d.blocks, inner, depth + 1).map(function (x) { return { type: x.tool, data: x.data }; });
      if (name === 'synced') {                                       // 2.5 (P6-6): Original {sid, blocks}, Kopie {sid}; src setzt der Server
        delete data.src;
        if (Array.isArray(d.blocks)) data.blocks = cleanClip(d.blocks, syncedInner(), depth + 1).map(function (x) { return { type: x.tool, data: x.data }; });
        else delete data.blocks;
      }
      if (name === 'columns') {
        data.cols = (Array.isArray(d.cols) ? d.cols : []).slice(0, 6).map(function (c) {
          return { blocks: cleanClip(c && c.blocks, inner, depth + 1).map(function (x) { return { type: x.tool, data: x.data }; }) };
        });
      }
      out.push({ tool: name, data: data });
    });
    return out;
  }
  function fixRefs(blocks) {
    var s = JSON.stringify(blocks.map(function (b) { return { tool: b.tool, data: b.data }; })), refs = {};
    (s.match(FILE_REF) || []).forEach(function (r) { refs[r] = 1; });
    return Promise.all(Object.keys(refs).map(function (r) {
      return api('POST', '/api/files/copy', { url: r, note: S.cur ? S.cur.id : null }).then(function (d) { refs[r] = d.url; });
    })).then(function () { return JSON.parse(s.replace(FILE_REF, function (r) { return refs[r]; })); });
  }
  document.addEventListener('paste', function (e) {
    if (TIPTAP) return;                                  // Tiptap: handlePaste in static/pm-tools-medien.js (gleiche Bausteine)
    var box = $('pg-editor'), t = e.target, p = pickedBlock();
    var inEd = box && t && t.nodeType === 1 && box.contains(t);
    if ((!inEd && !p) || !S.cur || readOnly() || !e.clipboardData) return;
    var blocks = clipBlocks(e.clipboardData);
    if (!blocks) return;
    e.preventDefault(); e.stopImmediatePropagation();
    var ed = p ? p.ed : edOf(t), anchorId = p ? p.blk.dataset.id : null, cid = S.cur.id;
    fixRefs(blocks).then(function (bl) {
      if (!S.cur || S.cur.id !== cid) return;
      bl = cleanClip(bl, toolsOf(ed));
      if (!bl.length) return;
      var i, replace = false;
      if (anchorId && ed.blocks.getBlockIndex) i = ed.blocks.getBlockIndex(anchorId) + 1;
      else {
        i = ed.blocks.getCurrentBlockIndex();
        var cur = i >= 0 ? ed.blocks.getBlockByIndex(i) : null;
        if (cur && cur.isEmpty && cur.name === 'paragraph') replace = true; else i = i < 0 ? ed.blocks.getBlocksCount() : i + 1;
      }
      bl.forEach(function (b, k) {
        ed.blocks.insert(b.tool, b.data, undefined, i + k, k === bl.length - 1, k === 0 && replace);
      });
      unpick(); S.dirtyBody = true; schedule();
    }).catch(function (err) { HK.toast(T('Einfügen fehlgeschlagen: {err}', { err: err.message })); });
  }, true);

  function openPicker(rect) {
    var pk = $('pg-picker'); pk.hidden = false;
    $('pg-picker-q').value = ''; renderPicker();
    // Erst rendern, dann mit der TATSAECHLICHEN Hoehe entscheiden: unter dem Text, sonst darueber
    var h = pk.offsetHeight, below = rect.bottom + 6, above = rect.top - 6 - h;
    var top = (below + h <= window.innerHeight - 8 || above < 8) ? Math.min(below, window.innerHeight - h - 8) : above;
    pk.style.top = Math.max(8, top) + 'px';
    pk.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - pk.offsetWidth - 8)) + 'px';
    $('pg-picker-q').focus();
  }
  function closePicker(restore) {
    $('pg-picker').hidden = true;
    if (restore && pick.range) {
      var c = pick.range.startContainer, h = (c.nodeType === 3 ? c.parentElement : c).closest('[contenteditable="true"]');
      if (h) h.focus();
      var s = window.getSelection(); s.removeAllRanges(); s.addRange(pick.range);
    }
  }
  function renderPicker() {
    var q = $('pg-picker-q').value.trim().toLowerCase(), list = $('pg-picker-list');
    list.textContent = ''; pick.items = []; pick.idx = 0;
    var pages = allPages().filter(function (p) { return (!S.cur || p.id !== S.cur.id) && (!q || label(p).toLowerCase().indexOf(q) >= 0); }).slice(0, 8);
    var svcs = S.services.filter(function (s) { return !q || (s.name + ' ' + s.host).toLowerCase().indexOf(q) >= 0; }).slice(0, 8);
    function item(text, sub, fn) {
      var b = el('button', 'picker-item'); b.type = 'button'; b.setAttribute('role', 'option');
      b.appendChild(el('span', 'picker-t', text)); if (sub) b.appendChild(el('span', 'picker-sub', sub));
      b.addEventListener('mousedown', function (e) { e.preventDefault(); });   // Fokus nicht verlieren
      b.addEventListener('click', fn); pick.items.push({ b: b, fn: fn }); list.appendChild(b);
    }
    if (pages.length) list.appendChild(el('div', 'menu-label', T('Seiten')));
    pages.forEach(function (p) { item((ti(p.icon) || '📄') + ' ' + label(p), '', function () { insertLink('/notes#' + p.id, (ti(p.icon) ? ti(p.icon) + ' ' : '') + label(p), 'note-link'); }); });
    if (svcs.length) list.appendChild(el('div', 'menu-label', T('Dienste')));
    svcs.forEach(function (s) { item(s.name, s.host, function () { insertLink(s.url, s.name, 'svc-link'); }); });
    if (q) {
      list.appendChild(el('div', 'menu-label', T('Neu')));
      item(T('+ Neue Seite „{name}“', { name: $('pg-picker-q').value.trim() }), '', function () {
        var title = $('pg-picker-q').value.trim();
        // link: false - der Verweis kommt hier an die Schreibmarke (sonst setzte der Server einen zweiten ans Ende, Bug 2151)
        api('POST', '/api/notes', { title: title, parent_id: S.cur ? S.cur.id : null, link: false }).then(function (d) {
          if (S.cur) { S.open[S.cur.id] = true; saveOpen(); }
          return loadList().then(function () { insertLink('/notes#' + d.id, '📄 ' + title, 'note-link'); });
        }).catch(function (err) { HK.toast(T('Seite nicht angelegt: {err}', { err: err.message })); });
      });
    }
    if (!pick.items.length) list.appendChild(el('div', 'pg-noresult', T('Nichts gefunden.')));
    highlight();
  }
  function highlight() { pick.items.forEach(function (it, i) { it.b.classList.toggle('on', i === pick.idx); if (i === pick.idx) it.b.scrollIntoView({ block: 'nearest' }); }); }
  function insertLink(href, text, cls) {
    closePicker(false);
    if (pick.insert) { var f = pick.insert; pick.insert = null; f(href, text, cls); return; }      // Tiptap (K.picker)
    var r = pick.range; if (!r) return;
    if (!r.collapsed) r.deleteContents();     // markierten Text durch den Verweis ersetzen
    var a = document.createElement('a'); a.href = href; a.className = cls; a.textContent = text;
    var sp = document.createTextNode('\u00a0');
    r.insertNode(sp); r.insertNode(a);
    // Klebt der Verweis direkt an einem Wort ("Keycloak.Verweis"), Leerzeichen davor setzen
    var prev = a.previousSibling;
    if (prev && prev.nodeType === 3 && prev.data.length && !/\s$/.test(prev.data)) a.parentNode.insertBefore(document.createTextNode(' '), a);
    var s = window.getSelection(), nr = document.createRange(); nr.setStartAfter(sp); nr.collapse(true); s.removeAllRanges(); s.addRange(nr);
    var holder = a.closest('[contenteditable="true"]'); if (holder) holder.focus();
    S.dirtyBody = true; schedule();
  }
  $('pg-picker-q').addEventListener('input', renderPicker);
  $('pg-picker-q').addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { e.preventDefault(); pick.idx = Math.min(pick.idx + 1, pick.items.length - 1); highlight(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); pick.idx = Math.max(pick.idx - 1, 0); highlight(); }
    else if (e.key === 'Enter') { e.preventDefault(); if (pick.items[pick.idx]) pick.items[pick.idx].fn(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePicker(true); }
  });
  document.addEventListener('mousedown', function (e) { if (!$('pg-picker').hidden && !$('pg-picker').contains(e.target)) closePicker(false); });

  // --- Rueckverweise ----------------------------------------------------------
  // Rueckverweise erst laden, wenn das Seitenende in die Naehe des sichtbaren Bereichs kommt (der Server durchsucht dafuer
  // alle Inhalte). Kurze Seiten: sofort sichtbar = sofort geladen. Merkpunkt (1 px) vor dem Abschnitt, weil der
  // Abschnitt selbst bis zum Ergebnis versteckt ist.
  var BLW = null;
  function scrollRoot(n) {
    for (var x = n && n.parentElement; x && x !== document.body; x = x.parentElement) {
      var o = getComputedStyle(x).overflowY; if (o === 'auto' || o === 'scroll') return x;
    }
    return null;
  }
  function loadBacklinks(id) {
    var sec = $('pg-backlinks'), ul = $('pg-backlinks-list');
    if (BLW) { BLW.disconnect(); BLW = null; }
    if (remoteId(id)) { sec.hidden = true; ul.textContent = ''; return; }   // andere Instanz: keine Rueckverweise (BUG-097)
    if (!window.IntersectionObserver) return fetchBacklinks(id);
    if (ul.dataset.id !== String(id)) { sec.hidden = true; ul.textContent = ''; }   // keine Liste der vorigen Seite stehen lassen
    var w = $('pg-bl-watch');
    if (!w) { w = el('div'); w.id = 'pg-bl-watch'; w.style.height = '1px'; w.setAttribute('aria-hidden', 'true'); sec.parentNode.insertBefore(w, sec); }
    var io = BLW = new IntersectionObserver(function (es) {
      if (!es.some(function (e) { return e.isIntersecting; })) return;
      io.disconnect(); if (BLW === io) BLW = null;
      fetchBacklinks(id);
    }, { root: scrollRoot(w), rootMargin: '600px 0px' });
    io.observe(w);
  }
  function fetchBacklinks(id) {
    var sec = $('pg-backlinks'), ul = $('pg-backlinks-list');
    api('GET', '/api/notes/' + id + '/backlinks').then(function (list) {
      if (!S.cur || S.cur.id !== id) return;
      ul.dataset.id = String(id); ul.textContent = ''; sec.hidden = !list.length;
      list.forEach(function (p) {
        var b = el('button', 'bl-item', (ti(p.icon) || '📄') + ' ' + label(p)); b.type = 'button';
        b.addEventListener('click', function () { openPage(p.id); });
        var li = el('li'); li.appendChild(b); ul.appendChild(li);
      });
    }).catch(function () { sec.hidden = true; });
  }


  // --- Favoriten --------------------------------------------------------------
  function renderRecent() {
    var box = $('pg-recent'); if (!box) return;
    var rec = recents().map(byId).filter(Boolean).slice(0, 5);
    box.hidden = !rec.length;
    var ul = $('pg-recent-list'); ul.textContent = '';
    rec.forEach(function (p) {
      var b = el('button', 'pg-fav' + (S.cur && S.cur.id === p.id ? ' on' : '')); b.type = 'button';
      b.appendChild(icoNode(p.icon, '📄', 'pg-ic')); b.appendChild(el('span', 'pg-name', label(p)));
      b.addEventListener('click', function () { openPage(p.id); });
      var li = el('li'); li.appendChild(b); ul.appendChild(li);
    });
  }
  function renderFavs() {
    renderRecent();
    var favs = S.pages.filter(function (p) { return p.pinned; });
    $('pg-favs').hidden = !favs.length;
    var ul = $('pg-fav-list');
    HK.treeNav.keep(ul, function () {                      // A11Y-11: Favoriten als flacher Baum, ein Tab-Stopp
      ul.textContent = '';
      favs.forEach(function (p, i) {
        var b = el('div', 'pg-fav' + (S.cur && S.cur.id === p.id ? ' on' : '')); b.setAttribute('data-tn-go', '');
        var ic = icoNode(p.icon, '📄', 'pg-ic'); ic.setAttribute('aria-hidden', 'true'); b.appendChild(ic); b.appendChild(el('span', 'pg-name', label(p)));
        b.addEventListener('click', function () { openPage(p.id); });
        var li = HK.treeNav.item(el('li', 'pg-fav-node'), { id: p.id, level: 1, pos: i + 1, size: favs.length, current: !!(S.cur && S.cur.id === p.id), name: label(p) });
        li.appendChild(b); ul.appendChild(li);
      });
    });
  }
  function setPinned(on) {
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, { pinned: on }).then(function () {
      S.cur.pinned = on; var p = byId(id); if (p) p.pinned = on; renderTree();
      HK.toast(on ? T('Zu Favoriten hinzugefügt') : T('Von Favoriten gelöst'));
    }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  }

  // --- Dialog (Versionsverlauf) -----------------------------------------------
  function openModal(title, build, small) {
    $('pg-modal').firstElementChild.classList.toggle('hk-dialog-s', !!small);
    $('pg-modal').classList.remove('no-x');
    $('pg-modal-title').textContent = title; var body = $('pg-modal-body'); body.textContent = '';
    S.modalClose = null;
    if ($('pg-modal').hidden) {                     // D08: Fokus danach zurueck zum Ausloeser (aus einem Menue: dessen Knopf)
      var a = document.activeElement;
      if (!a || a === document.body || !a.isConnected || (a.closest && a.closest('.menu'))) a = (HK.lastMenuOwner && HK.lastMenuOwner()) || a;
      S.modalBack = a;
    }
    build(body); $('pg-modal').hidden = false; $('pg-modal-close').focus();
  }
  function closeModal() {
    var b = S.modalBack; S.modalBack = null;
    $('pg-modal').hidden = true; var f = S.modalClose; S.modalClose = null; if (f) f();
    if (b && !b.isConnected && b.className && typeof b.className === 'string') {      // neu gezeichnet (z. B. Datenbank-Leiste): gleicher Knopf
      var same = Array.prototype.filter.call(document.querySelectorAll('.' + b.className.trim().split(/\s+/).join('.')),
        function (x) { return x.textContent === b.textContent; });
      b = same[0] || null;
    }
    if (b && b.isConnected && $('pg-modal').hidden && typeof b.focus === 'function') try { b.focus(); } catch (e) { /* egal */ }
  }
  // D08: Tab bleibt im Dialog (aria-modal)
  $('pg-modal').addEventListener('keydown', function (e) {
    if (e.key !== 'Tab') return;
    var f = Array.prototype.filter.call(this.querySelectorAll('button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])'),
      function (x) { return !x.disabled && x.getClientRects().length; });
    if (!f.length) return;
    var a = f[0], z = f[f.length - 1];
    if (e.shiftKey && (document.activeElement === a || !this.contains(document.activeElement))) { e.preventDefault(); z.focus(); }
    else if (!e.shiftKey && (document.activeElement === z || !this.contains(document.activeElement))) { e.preventDefault(); a.focus(); }
  });
  $('pg-modal-close').addEventListener('click', closeModal);
  $('pg-modal').addEventListener('mousedown', function (e) { if (e.target === this) closeModal(); });

  var fVer = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  function openVersions() {
    var id = S.cur.id;
    save().then(function () { return api('GET', '/api/notes/' + id + '/versions'); }).then(function (list) {
      openModal(T('Versionsverlauf'), function (body) {
        if (!list.length) { body.appendChild(el('p', 'nt-empty', T('Noch keine früheren Versionen. Beim Bearbeiten sichert Saga höchstens alle 5 Minuten, nach einer Pause und beim Verlassen der Seite einen Stand (bis zu 50 pro Seite).'))); return; }
        var wrap = el('div', 'ver'), ul = el('ul', 'ver-list'), prev = el('div', 'ver-prev');
        prev.appendChild(el('p', 'nt-empty', T('Version auswählen, um sie anzusehen.')));
        list.forEach(function (v) {
          var b = el('button', 'ver-item'); b.type = 'button';
          b.appendChild(el('span', 'ver-date', fVer.format(new Date(v.created * 1000))));
          b.appendChild(el('span', 'ver-title', v.title || T('Unbenannt')));
          if (v.author) {
            var vb = el('span', 'ver-by'), va = el('span', 'ver-av', (v.author.name || '?').charAt(0).toUpperCase());
            va.setAttribute('aria-hidden', 'true'); vb.appendChild(HK.avatarImg(va, v.author.avatar, 17));
            vb.appendChild(document.createTextNode(T('von {name}', { name: v.author.name }))); b.appendChild(vb);
          }
          else if (v.by === 'me') b.appendChild(el('span', 'ver-by', T('von dir')));     // "unknown": aeltere Fassung ohne Autor (BUG-092)
          b.addEventListener('click', function () {
            [].forEach.call(ul.querySelectorAll('.ver-item'), function (x) { x.classList.toggle('on', x === b); });
            api('GET', '/api/notes/' + id + '/versions/' + v.id).then(function (d) {
              prev.textContent = '';
              prev.appendChild(el('div', 'ver-prev-title', d.title || T('Unbenannt')));
              prev.appendChild(el('div', 'ver-prev-text', d.text || T('(leer)')));
              var r = el('button', 'btn', T('Diese Version wiederherstellen')); r.type = 'button';
              r.addEventListener('click', function () {
                HK.ask({ title: T('Diese Version wiederherstellen?'),
                         text: T('Der Inhalt der Seite wird durch die Version vom {date} ersetzt. Der jetzige Stand wird vorher als Version gesichert – du kannst ihn jederzeit zurückholen.', { date: fVer.format(new Date(v.created * 1000)) }),
                         ok: T('Wiederherstellen') }).then(function (yes) { if (yes) restore(); });
              });
              function restore() {
                api('POST', '/api/notes/' + id + '/versions/' + v.id + '/restore').then(function () {
                  closeModal(); clearTimeout(S.timer); S.dirtyBody = S.dirtyTitle = false;
                  return loadList().then(function () { return openPage(id); });
                }).then(function () { HK.toast(T('Version wiederhergestellt – der bisherige Stand ist als Version gesichert.')); })
                  .catch(function (err) { HK.toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
              }
              prev.appendChild(r);
            });
          });
          var li = el('li'); li.appendChild(b); ul.appendChild(li);
        });
        wrap.appendChild(ul); wrap.appendChild(prev); body.appendChild(wrap);
      });
    }).catch(function (err) { HK.toast(T('Versionen nicht geladen: {err}', { err: err.message })); });
  }

  // --- Export (Download ueber fetch, weil die API einen eigenen Header verlangt) ---
  function downloadFile(url, fallback) {
    return fetch(url, { credentials: 'same-origin', headers: { 'X-Saga': '1' } }).then(function (r) {
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (d) { throw new Error(d.error || ('HTTP ' + r.status)); });
      var cd = r.headers.get('Content-Disposition') || '', m = cd.match(/filename\*=UTF-8''([^;]+)/);
      var name = m ? decodeURIComponent(m[1]) : fallback;
      return r.blob().then(function (b) {
        var u = URL.createObjectURL(b), a = el('a'); a.href = u; a.download = name;
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(u); }, 2000);
      });
    }).catch(function (err) { HK.toast(T('Export fehlgeschlagen: {err}', { err: err.message })); });
  }
  function exportPage(withSub) {
    var id = S.cur.id;
    save().then(function () {
      return fetch('/api/notes/' + id + '/export' + (withSub ? '?sub=1' : ''), { credentials: 'same-origin', headers: { 'X-Saga': '1' } });
    }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      var cd = r.headers.get('Content-Disposition') || '', m = cd.match(/filename\*=UTF-8''([^;]+)/);
      var name = m ? decodeURIComponent(m[1]) : (withSub ? 'export.zip' : 'export.md');
      return r.blob().then(function (b) {
        var u = URL.createObjectURL(b), a = el('a'); a.href = u; a.download = name;
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(u); }, 2000);
      });
    }).catch(function (err) { HK.toast(T('Export fehlgeschlagen: {err}', { err: err.message })); });
  }

  // --- Papierkorb -------------------------------------------------------------
  var fDay = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  var fDate = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric' });
  function showTrash() {
    save().then(function () {
      hideView();
      S.cur = null; $('page').hidden = true; $('pg-empty').hidden = true; $('pg-trash').hidden = false;
      history.replaceState(null, '', location.pathname); document.title = T('Papierkorb') + ' · ' + T('Seiten');
      renderTree(); return loadTrash();
    });
  }
  function loadTrash() {
    return api('GET', '/api/trash').then(function (list) {
      var ul = $('pg-trash-list'); ul.textContent = '';
      $('pg-trash-empty').hidden = !list.length;
      if (!list.length) { ul.appendChild(el('li', 'nt-empty', T('Der Papierkorb ist leer.'))); return; }
      list.forEach(function (p) {
        var li = el('li', 'trash-item'), info = el('div', 'trash-info');
        info.appendChild(el('span', 'trash-name', (ti(p.icon) || '📄') + ' ' + label(p)));
        info.appendChild(el('span', 'trash-meta', T('gelöscht {date}', { date: fDay.format(new Date(p.deleted_at * 1000)) }) +
          (p.subpages ? ' · ' + T('mit {sub}', { sub: nSub(p.subpages) }) : '') +
          ' · ' + T('endgültig weg am {date}', { date: fDate.format(new Date(p.purge_at * 1000)) })));
        var rb = el('button', 'btn', T('Wiederherstellen')); rb.type = 'button';
        rb.addEventListener('click', function () {
          api('POST', '/api/trash/' + p.id + '/restore').then(function () { return Promise.all([loadList(), loadTrash()]); })
            .then(function () { HK.toast(T('„{name}“ wiederhergestellt', { name: label(p) }), T('Öffnen'), function () { openPage(p.id); }); })
            .catch(function (err) { HK.toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
        });
        var db = el('button', 'linkbtn danger', T('Endgültig löschen')); db.type = 'button';
        db.addEventListener('click', function () {
          if (!confirm(p.subpages ? T('„{name}“ und {sub} endgültig löschen? Das lässt sich nicht rückgängig machen.', { name: label(p), sub: nSub(p.subpages) })
                               : T('„{name}“ endgültig löschen? Das lässt sich nicht rückgängig machen.', { name: label(p) }))) return;
          api('DELETE', '/api/trash/' + p.id).then(loadTrash).catch(function (err) { HK.toast(T('Nicht gelöscht: {err}', { err: err.message })); });
        });
        li.appendChild(info); li.appendChild(rb); li.appendChild(db); ul.appendChild(li);
      });
    });
  }
  $('pg-trash-btn').addEventListener('click', showTrash);
  // Design-Runde (UX-7): "Papierkorb" in der Leiste markiert, solange er offen ist (#pg-trash wird an vielen Stellen versteckt)
  if (window.MutationObserver) new MutationObserver(function () {
    var on = !$('pg-trash').hidden; $('pg-trash-btn').classList.toggle('on', on);
    if (on) $('pg-trash-btn').setAttribute('aria-current', 'page'); else $('pg-trash-btn').removeAttribute('aria-current');
  }).observe($('pg-trash'), { attributes: true, attributeFilter: ['hidden'] });
  // Aufgaben und Termine als eigene Ansicht in der Seitenleiste (wie in den Apps) - dieselben Bausteine wie die Seiten-Bloecke
  var VIEW = null;
  function hideView() {
    if (!VIEW) return; VIEW = null; $('pg-view').hidden = true; $('pg-view-body').textContent = '';
    ['pg-nav-tasks', 'pg-nav-events'].forEach(function (id) { var b = $(id); if (b) b.classList.remove('on'); });
  }
  function showView(kind) {
    save().then(function () {
      hideView(); VIEW = kind;
      S.cur = null; $('page').hidden = true; $('pg-empty').hidden = true; $('pg-trash').hidden = true; $('pg-view').hidden = false;
      history.replaceState(null, '', location.pathname);
      var title = kind === 'tasks' ? T('Aufgaben') : T('Termine');
      $('pg-view-title').textContent = (kind === 'tasks' ? '✓ ' : '🗓 ') + title; document.title = title + ' · ' + T('Seiten');
      var w = kind === 'tasks' ? new TasksTool().render() : new CalendarTool({ data: { view: 'month' } }).render();
      $('pg-view-body').appendChild(w);
      var b = $(kind === 'tasks' ? 'pg-nav-tasks' : 'pg-nav-events'); if (b) b.classList.add('on');
      renderTree();
    });
  }
  if ($('pg-nav-tasks')) $('pg-nav-tasks').addEventListener('click', function () { showView('tasks'); });
  if ($('pg-nav-events')) $('pg-nav-events').addEventListener('click', function () { showView('events'); });
  $('pg-trash-empty').addEventListener('click', function () {
    if (!confirm(T('Papierkorb endgültig leeren? Das lässt sich nicht rückgängig machen.'))) return;
    api('POST', '/api/trash/empty').then(loadTrash).catch(function (err) { HK.toast(T('Nicht geleert: {err}', { err: err.message })); });
  });

  // --- Schnellsuche (Strg/Cmd+K): gemeinsames Modul static/qs.js (auch auf Heute/Chats ueber static/side.js) ----------
  var isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  $('pg-qs-kbd').textContent = isMac ? '⌘K' : T('Strg') + ' K';
  var QS = HK.quickSearch({
    pages: allPages, byId: byId, recents: function () { return recents(); }, label: label, tags: tagsOf, grpIc: function () { return grpIc(); },
    icon: function (p) { return ti(p.icon); },
    path: function (p) { return (p.owner ? p.owner.name + (ancestors(p.id).length ? ' · ' : '') : '') + ancestors(p.id).map(label).join(' / '); },
    open: function (id) { openPage(id); },
    create: function (title) { api('POST', '/api/notes', { title: title }).then(function (d) { return loadList().then(function () { return openPage(d.id); }); }); },
    actions: function () { return actions(); },
    web: document.body.dataset.web === '1'               // SearXNG eingerichtet: "Im Web suchen" (frueher Suchfeld auf Heute)
  });
  function openQS(o) { QS.open(o); }
  // UX-41: Strg/⌘+Alt+N = neue leere Seite (static/shortcuts.js; auf Heute/Chats ueber /notes?new=blank)
  if (!EMBED) HK.newBlankPage = function () { newPage(null); };
  $('pg-qs-btn').addEventListener('click', function () { openQS(); });
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k') {
      // Mit markiertem Text im Editor gehoert Strg/Cmd+K dem Link-Werkzeug von Editor.js
      var sel = window.getSelection();
      if (sel && !sel.isCollapsed && $('pg-editor').contains(sel.anchorNode)) return;
      e.preventDefault(); openQS({ key: true });
    }
    // preventDefault: Esc schliesst NUR den Dialog - nicht danach auch noch den Peek, in dem er steckt (Bughunt 2)
    else if (e.key === 'Escape' && !$('pg-modal').hidden) { e.preventDefault(); closeModal(); }
  });


  // --- Inline-Werkzeug "Datum": markierten Text ("morgen", "Freitag", "12.10.") zum Datums-Chip machen.
  // Meldet Editor.js ausserdem <time datetime> an - sonst wuerden @-Daten beim Speichern entfernt.
  // Block-Menue (⋮⋮) -> "Kommentieren": Unterhaltung zu diesem Block in der Seitenleiste (static/comments.js)
  function CommentTune(o) { this.block = o.block; }
  CommentTune.isTune = true;
  CommentTune.prototype.render = function () {
    var self = this;
    return { icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg>',
             title: T('Kommentieren'), closeOnActivate: true,
             onActivate: function () { if (window.HKComments && self.block) HKComments.openBlock(self.block.id); } };
  };
  // --- Seite gestalten (2.5): Block-Menue ⋮⋮ (G5) mit Farbe (G3), Duplizieren, Link zum Block -----------------------------
  // Reihenfolge im Menue: Einstellungen des Blocks (Editor.js), "Umwandeln in", Farbe, Duplizieren, Link, Kommentieren, dann
  // Nach oben / Loeschen / Nach unten. Lesen/Kommentieren (bzw. gesperrt): nur Link und Kommentieren.
  var BLOCK_TUNES = ['hkstyle', 'hkdup', 'hkmove', 'hksync', 'hklink', 'hkcomment', 'hkconflict'];
  var STYLE_TYPES = { paragraph: 1, header: 1, list: 1, quote: 1, toggle: 1, callout: 1, checklist: 1 };   // wie saga/notes.py
  var DUP_TYPES = { paragraph: 1, header: 1, list: 1, quote: 1, code: 1, toggle: 1, callout: 1, delimiter: 1, table: 1, image: 1 };
  var COLOR_NAMES = { gray: T('Grau'), brown: T('Braun'), orange: T('Orange'), yellow: T('Gelb'), green: T('Grün'), blue: T('Blau'),
                      purple: T('Lila'), pink: T('Rosa'), red: T('Rot') };
  var STYLE_OF = new WeakMap();                      // .ce-block__content -> StyleTune (Farbe per Slash/Cmd+/ setzen)
  function cleanStyle(st) {                         // wie der Server: nur Palette, bg nur true
    if (!st || typeof st !== 'object' || COLORS.indexOf(st.c) < 0) return null;
    return st.bg === true ? { c: st.c, bg: true } : { c: st.c };
  }
  function StyleTune(o) { this.api = o.api; this.block = o.block; this.data = cleanStyle(o.data); this.box = null; }
  StyleTune.isTune = true;
  StyleTune.prototype.wrap = function (content) { this.box = content; STYLE_OF.set(content, this); this.paint(); return content; };
  StyleTune.prototype.paint = function () {
    var b = this.box; if (!b) return;
    COLORS.forEach(function (c) { b.classList.remove('hk-c-' + c, 'hk-bg-' + c); });
    if (this.data) b.classList.add((this.data.bg ? 'hk-bg-' : 'hk-c-') + this.data.c);
  };
  StyleTune.prototype.set = function (st) {
    this.data = cleanStyle(st); this.paint();
    if (this.block && this.block.dispatchChange) this.block.dispatchChange();
    if (!S.loading) { S.dirtyBody = true; schedule(); }
  };
  StyleTune.prototype.save = function () { return this.data || undefined; };
  StyleTune.prototype.render = function () {
    var self = this, name = this.block && this.block.name;
    if (!STYLE_TYPES[name] || readOnly()) return [];
    var cur = this.data, items = [{ title: T('Standard'), icon: '<span class="hk-sw">A</span>', isActive: !cur, closeOnActivate: true,
      onActivate: function () { self.set(null); } }, { type: 'separator' }];
    COLORS.forEach(function (c) {
      items.push({ title: COLOR_NAMES[c], icon: '<span class="hk-sw hk-c-' + c + '">A</span>', isActive: !!cur && cur.c === c && !cur.bg,
        closeOnActivate: true, onActivate: function () { self.set({ c: c }); } });
    });
    items.push({ type: 'separator' });
    COLORS.forEach(function (c) {
      items.push({ title: T('{farbe} (Hintergrund)', { farbe: COLOR_NAMES[c] }), icon: '<span class="hk-sw hk-bg-' + c + '">A</span>',
        isActive: !!cur && cur.c === c && !!cur.bg, closeOnActivate: true, onActivate: function () { self.set({ c: c, bg: true }); } });
    });
    return { icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 19l5.5-14h3L19 19M7.4 13h9.2"/></svg>',
             title: T('Farbe'), name: 'hk-color', children: { searchable: false, items: items } };
  };
  // Block an einem Element (Absatz, Titel ...) einfaerben - fuer "/rot", "/blau hintergrund" und Cmd+/
  function styleAt(node, st) {
    if (TIPTAP) return !!(S.editor && S.editor.styleAt && S.editor.styleAt(node, st));
    // Blockelement (data-block-id, Editor-Fassade) oder ein Element darin
    var box = node && node.hasAttribute && node.hasAttribute('data-block-id') ? node.querySelector(':scope > .ce-block__content')
      : node && node.closest ? node.closest('.ce-block__content') : null, tune = box && STYLE_OF.get(box);
    if (!tune || !STYLE_TYPES[tune.block && tune.block.name]) return false;
    tune.set(st); return true;
  }
  // "/rot", "/rot hintergrund", "/red bg" (Farbnamen der eingestellten Sprache und die Palette-Namen) -> {c, bg} | null
  function slashColor(q) {
    var n = String(q || '').replace(/ /g, ' ').trim().toLowerCase(), bg = false, words = [T('Hintergrund').toLowerCase(), 'bg', 'background'];
    if (!n) return null;
    for (var i = 0; i < words.length; i++) {
      var w = ' ' + words[i];
      if (n.length > w.length && n.slice(-w.length) === w) { bg = true; n = n.slice(0, -w.length).trim(); break; }
    }
    for (var k = 0; k < COLORS.length; k++) {
      var c = COLORS[k];
      if (n === c || n === COLOR_NAMES[c].toLowerCase()) return bg ? { c: c, bg: true } : { c: c };
    }
    return null;
  }
  function DupTune(o) { this.api = o.api; this.block = o.block; }
  DupTune.isTune = true;
  DupTune.prototype.render = function () {
    var self = this, name = this.block && this.block.name;
    if (readOnly()) return [];
    return { icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>',
             title: T('Duplizieren'), secondaryLabel: isMac ? '⌘D' : T('Strg') + '+D', isDisabled: !DUP_TYPES[name], closeOnActivate: true,
             onActivate: function () { dupBlock(self.api, self.block); } };
  };
  // Block samt Farbe (tunes) direkt darunter kopieren (auch Cmd+D, static/keys.js)
  function dupBlock(eapi, blk) {
    if (!blk || !DUP_TYPES[blk.name]) { HK.toast(T('Diesen Block bitte über das Block-Menü kopieren')); return Promise.resolve(); }
    var i = eapi.blocks.getBlockIndex(blk.id);
    return blk.save().then(function (s) {
      if (!s) return;
      var nb = eapi.blocks.insert(s.tool, s.data, undefined, i + 1, true);
      styleBlock(nb, s.tunes && s.tunes.hkstyle);
      try { eapi.caret.setToBlock(i + 1, 'end'); } catch (e) { /* ohne Textfeld */ }
    });
  }
  // Farbe an einen eben eingefuegten Block (blocks.insert kennt keine tunes; update wuerde den Block neu bauen)
  function styleBlock(nb, st) {
    st = cleanStyle(st);
    var box = st && nb && nb.holder ? nb.holder.querySelector('.ce-block__content') : null, tune = box && STYLE_OF.get(box);
    if (tune) tune.set(st);
  }

  // 2.5 (P3 Stufe 1): Konfliktblock - der Server hat zwei Fassungen desselben Absatzes nicht zusammenfuehren koennen; die
  // andere Fassung steht an ihrer Stelle, diese (die eigene bzw. die einer anderen Person) direkt darunter. Uebernehmen =
  // diese ersetzt das Original (tunes.hkconflict.of), Verwerfen = diese Fassung entfernen.
  function ConflictTune(o) { this.api = o.api; this.block = o.block; this.data = o.data && typeof o.data === 'object' ? o.data : null; }
  ConflictTune.isTune = true;
  ConflictTune.prototype.render = function () { return []; };
  ConflictTune.prototype.save = function () { return this.data || undefined; };
  ConflictTune.prototype.wrap = function (content) {
    var self = this; if (!this.data) return content;
    content.classList.add('hk-conflict');
    var bar = el('div', 'hk-cf-bar'); bar.contentEditable = 'false'; bar.dataset.mutationFree = 'true';
    var who = this.data.name ? T('Fassung von {name}', { name: this.data.name }) : T('Andere Fassung');
    bar.appendChild(el('span', 'hk-cf-t', '⚠ ' + who + ' – ' + T('gleichzeitig geändert')));
    if (!readOnly()) {
      var take = el('button', 'btn btn-sm hk-cf-take', T('Übernehmen')); take.type = 'button';
      var drop = el('button', 'btn btn-sm hk-cf-drop', T('Verwerfen')); drop.type = 'button';
      take.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); self.resolve(true); });
      drop.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); self.resolve(false); });
      bar.appendChild(take); bar.appendChild(drop);
    }
    content.insertBefore(bar, content.firstChild);
    this.box = content; this.bar = bar;
    return content;
  };
  ConflictTune.prototype.resolve = function (keep) {
    var bapi = this.api.blocks, id = this.block && this.block.id, of = this.data && this.data.of;
    if (!keep) { var i = bapi.getBlockIndex(id); if (i >= 0) bapi.delete(i); }
    else {
      var orig = of ? bapi.getById(of) : null;
      if (orig) { var j = bapi.getBlockIndex(of); if (j >= 0) bapi.delete(j); }
      this.data = null; if (this.bar) this.bar.remove(); if (this.box) this.box.classList.remove('hk-conflict');
      if (this.block && this.block.dispatchChange) this.block.dispatchChange();
    }
    S.dirtyBody = true; schedule();
  };
  function LinkTune(o) { this.block = o.block; }
  LinkTune.isTune = true;
  LinkTune.prototype.render = function () {
    var self = this;
    return { icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>',
             title: T('Link zum Block kopieren'), closeOnActivate: true,
             onActivate: function () {
               var h = self.block && self.block.holder;
               if (h && h.parentNode && h.parentNode.closest && h.parentNode.closest('.col, .tgl-body')) { HK.toast(T('Link zu Blöcken in Toggles/Spalten: bitte den äußeren Block verlinken')); }
               copyLink(self.block && self.block.id);
             } };
  };

  // Bild (2.5, G2): Editor.js-Bildwerkzeug um Breite (10-100 %) und Ausrichtung ergaenzen - als Unterklasse, damit Daten,
  // die das Werkzeug nicht kennt (andere Clients), beim Speichern erhalten bleiben
  var IMG_KNOWN = { file: 1, caption: 1, withBorder: 1, withBackground: 1, stretched: 1, width: 1, align: 1 };
  var ALIGNS = { left: 1, center: 1, right: 1 };
  function sizeW(v) { return typeof v === 'number' && isFinite(v) ? Math.min(100, Math.max(10, Math.round(v))) : null; }
  function hkImage(Base) {
    if (!Base || typeof Reflect === 'undefined') return Base;
    if (Base.hkWrapped) return Base.hkWrapped;
    function HKImage(o) {
      var self = Reflect.construct(Base, [o], HKImage), d = (o && o.data) || {};
      self.hkExtra = {}; Object.keys(d).forEach(function (k) { if (!IMG_KNOWN[k]) self.hkExtra[k] = d[k]; });
      self.hkW = sizeW(d.width); self.hkA = ALIGNS[d.align] ? d.align : null; self.hkRo = !!(o && o.readOnly);
      return self;
    }
    HKImage.prototype = Object.create(Base.prototype); HKImage.prototype.constructor = HKImage;
    Object.setPrototypeOf(HKImage, Base);             // Editor.js liest toolbox, pasteConfig ... an der Klasse
    HKImage.prototype.render = function () {
      var w = Base.prototype.render.call(this); this.hkBox = w;
      sizable(this, w, function () { return w.querySelector('.image-tool__image'); });
      return w;
    };
    HKImage.prototype.renderSettings = function () {
      var own = Base.prototype.renderSettings.call(this) || [];
      return (Array.isArray(own) ? own : [own]).concat(alignItems(this));
    };
    HKImage.prototype.save = function () {
      var d = Base.prototype.save.call(this), out = Object.assign({}, this.hkExtra, d);
      if (this.hkW) out.width = this.hkW;
      if (this.hkA) out.align = this.hkA;
      return out;
    };
    Base.hkWrapped = HKImage;
    return HKImage;
  }
  // 2.5 (G12/G13): Einfache Tabelle - Hülle um das Editor.js-Plugin: erste Spalte als Kopf (headCol), Spaltenbreiten in %
  // (colWidths), Farben je Zeile/Spalte/Zelle (colors r/c/x). Fremde Felder bleiben erhalten (Regel 0); der Server
  // bereinigt (saga/pages.py _clean_table). Farben/Breiten setzt nur das Web, Apps zeigen sie an.
  var TBL_KNOWN = { withHeadings: 1, stretched: 1, content: 1 };
  function hkTable(Base) {
    if (!Base || typeof Reflect === 'undefined') return Base;
    if (Base.hkWrapped) return Base.hkWrapped;
    function HKTable(o) {
      var self = Reflect.construct(Base, [o], HKTable), d = (o && o.data) || {};
      self.hkExtra = {}; Object.keys(d).forEach(function (k) { if (!TBL_KNOWN[k]) self.hkExtra[k] = JSON.parse(JSON.stringify(d[k])); });
      self.hkRo = !!(o && o.readOnly); self.hkCell = null;
      return self;
    }
    HKTable.prototype = Object.create(Base.prototype); HKTable.prototype.constructor = HKTable;
    Object.setPrototypeOf(HKTable, Base);
    HKTable.prototype.render = function () {
      var w = Base.prototype.render.call(this), self = this; this.hkBox = w; w.classList.add('hk-tbl');
      w.addEventListener('focusin', function (e) { var c = e.target.closest && e.target.closest('.tc-cell'); if (c) self.hkCell = tblPos(w, c); });
      w.addEventListener('mousedown', function (e) { var c = e.target.closest && e.target.closest('.tc-cell'); if (c) self.hkCell = tblPos(w, c); });
      if (window.MutationObserver) {
        var q = 0; new MutationObserver(function () { if (!q) q = requestAnimationFrame(function () { q = 0; tblPaint(self); }); })
          .observe(w, { childList: true, subtree: true });
      }
      setTimeout(function () { tblPaint(self); }, 0);
      return w;
    };
    HKTable.prototype.renderSettings = function () {
      var own = Base.prototype.renderSettings.call(this) || [], self = this;
      own = Array.isArray(own) ? own : [own];
      if (this.hkRo || readOnly()) return own;
      var ic = function (d) { return '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + d + '"/></svg>'; };
      var x = this.hkExtra, cell = this.hkCell;
      function changed() { tblPaint(self); sizeChanged(self); }
      var items = [{ icon: ic('M4 5h16v14H4zM9 5v14'), title: T('Erste Spalte als Kopf'), isActive: !!x.headCol, closeOnActivate: true,
        onActivate: function () { if (x.headCol) delete x.headCol; else x.headCol = true; changed(); } }];
      if (cell) {
        var palette = function (kind, key) {
          var cur = ((x.colors || {})[kind] || {})[key];
          return [['', T('Keine Farbe')]].concat(COLORS.map(function (c) { return [c, TBL_CNAME[c]]; })).map(function (c) {
            return { icon: '<span class="tbl-sw tbl-bg-' + (c[0] || 'none') + '"></span>', title: c[1], isActive: (cur || '') === c[0], closeOnActivate: true,
              onActivate: function () {
                var cs = x.colors = x.colors || {}, m = cs[kind] = cs[kind] || {};
                if (c[0]) m[key] = c[0]; else delete m[key];
                if (!Object.keys(m).length) delete cs[kind];
                if (!Object.keys(cs).length) delete x.colors;
                changed();
              } };
          });
        };
        items.push({ icon: ic('M4 9h16M4 15h16'), title: T('Zeile einfärben'), children: { items: palette('r', String(cell[0])) } });
        items.push({ icon: ic('M9 4v16M15 4v16'), title: T('Spalte einfärben'), children: { items: palette('c', String(cell[1])) } });
        items.push({ icon: ic('M7 7h10v10H7z'), title: T('Zelle einfärben'), children: { items: palette('x', cell[0] + ',' + cell[1]) } });
        [[5, T('Spalte breiter'), 'M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4'], [-5, T('Spalte schmaler'), 'M2 12h6M22 12h-6M6 8l4 4-4 4M18 8l-4 4 4 4']].forEach(function (b) {
          items.push({ icon: ic(b[2]), title: b[1], closeOnActivate: false, onActivate: function () { tblWiden(self, cell[1], b[0]); changed(); } });
        });
      }
      if (x.colWidths) items.push({ icon: ic('M4 6h16M4 12h16M4 18h16'), title: T('Spalten gleich breit'), closeOnActivate: true, onActivate: function () { delete x.colWidths; changed(); } });
      return own.concat(items);
    };
    HKTable.prototype.save = function () {
      var d = Base.prototype.save.call(this), out = Object.assign({}, this.hkExtra, d), n = Math.max.apply(null, [0].concat((d.content || []).map(function (r) { return r.length; })));
      if (out.colWidths && out.colWidths.length !== n) delete out.colWidths;     // Spalten geaendert: Breiten neu (gleich)
      return out;
    };
    Base.hkWrapped = HKTable;
    return HKTable;
  }
  var TBL_CNAME = { gray: T('Grau'), brown: T('Braun'), orange: T('Orange'), yellow: T('Gelb'), green: T('Grün'), blue: T('Blau'), purple: T('Lila'), pink: T('Rosa'), red: T('Rot') };
  function tblPos(w, cell) { var row = cell.parentNode, rows = [].slice.call(w.querySelectorAll('.tc-row')); return [rows.indexOf(row), [].indexOf.call(row.children, cell)]; }
  function tblWiden(t, col, delta) {
    var w = t.hkBox, n = w ? (w.querySelector('.tc-row') || { children: [] }).children.length : 0; if (n < 2) return;
    var cw = (t.hkExtra.colWidths && t.hkExtra.colWidths.length === n) ? t.hkExtra.colWidths.slice() : Array.from({ length: n }, function () { return 100 / n; });
    var nv = Math.max(5, Math.min(90, cw[col] + delta)), d = nv - cw[col], rest = 100 - cw[col];
    if (!d || rest <= 0) return;
    cw = cw.map(function (x, i) { return i === col ? nv : Math.max(5, x - d * x / rest); });
    var tot = cw.reduce(function (a, b) { return a + b; }, 0);
    t.hkExtra.colWidths = cw.map(function (x) { return Math.round(x * 1000 / tot) / 10; });
  }
  function tblPaint(t) {                           // Breiten/Kopfspalte/Farben auf das gerenderte Raster anwenden
    var w = t.hkBox, x = t.hkExtra || {}; if (!w) return;
    var rows = [].slice.call(w.querySelectorAll('.tc-row')), n = rows.length ? rows[0].children.length : 0;
    var cw = x.colWidths && x.colWidths.length === n ? x.colWidths : null, cs = x.colors || {};
    w.classList.toggle('hk-tbl-hcol', !!x.headCol);
    rows.forEach(function (r, i) {
      r.style.gridTemplateColumns = cw ? cw.map(function (p) { return 'minmax(10px,' + p + 'fr)'; }).join(' ') : '';
      [].forEach.call(r.children, function (c, j) {
        var col = (cs.x || {})[i + ',' + j] || (cs.r || {})[String(i)] || (cs.c || {})[String(j)];
        COLORS.forEach(function (k) { c.classList.toggle('tbl-bg-' + k, col === k); });
      });
    });
  }
  // Ausrichtung im Block-Menue (Bild, Player)
  function alignItems(t) {
    if (t.hkRo || readOnly()) return [];
    return [['left', T('Linksbündig'), 'M4 6h16M4 10h10M4 14h16M4 18h10'], ['center', T('Zentriert'), 'M4 6h16M7 10h10M4 14h16M7 18h10'],
            ['right', T('Rechtsbündig'), 'M4 6h16M10 10h10M4 14h16M10 18h10']].map(function (a) {
      return { icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="' + a[2] + '"/></svg>',
               title: a[1], toggle: 'hk-align', isActive: (t.hkA || 'center') === a[0], closeOnActivate: true,
               onActivate: function () { t.hkA = a[0]; paintSize(t); sizeChanged(t); } };
    });
  }
  function paintSize(t) {
    var w = t.hkBox; if (!w) return;
    w.classList.add('hk-sz');
    w.classList.toggle('hk-iw', !!t.hkW);
    if (t.hkW) w.style.setProperty('--iw', t.hkW + '%'); else w.style.removeProperty('--iw');
    ['left', 'center', 'right'].forEach(function (a) { w.classList.toggle('hk-al-' + a, (t.hkA || 'center') === a); });
  }
  function sizeChanged(t) {
    if (t.block && t.block.dispatchChange) t.block.dispatchChange();
    if (!S.loading) { S.dirtyBody = true; schedule(); }
  }
  // Griffe links/rechts (wie Notion): Breite live, beim Loslassen speichern; Doppelklick = Standardbreite
  function sizable(t, w, target) {
    paintSize(t);
    if (t.hkRo || roRole()) return;
    ['l', 'r'].forEach(function (side) {
      var h = el('div', 'hk-rs hk-rs-' + side); h.contentEditable = 'false'; h.dataset.mutationFree = 'true';
      h.setAttribute('aria-hidden', 'true'); h.title = T('Ziehen ändert die Breite, Doppelklick setzt sie zurück');
      h.addEventListener('mousedown', function (e) { e.stopPropagation(); });
      h.addEventListener('dblclick', function (e) { e.preventDefault(); e.stopPropagation(); if (t.hkW) { t.hkW = null; paintSize(t); sizeChanged(t); } });
      h.addEventListener('pointerdown', function (e) {
        if (readOnly() || e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        var box = w.getBoundingClientRect(), before = t.hkW;
        if (!box.width) return;
        try { h.setPointerCapture(e.pointerId); } catch (x) { /* egal */ }
        document.body.classList.add('hk-resizing');
        function mv(ev) {
          var al = t.hkA || 'center', px = al === 'left' ? ev.clientX - box.left : al === 'right' ? box.right - ev.clientX
            : 2 * Math.abs(ev.clientX - (box.left + box.width / 2));
          var pct = Math.min(100, Math.max(10, Math.round(Math.abs(px) / box.width * 100)));
          if (pct !== t.hkW) { t.hkW = pct >= 100 ? null : pct; paintSize(t); }
        }
        function up() {
          h.removeEventListener('pointermove', mv); h.removeEventListener('pointerup', up); h.removeEventListener('pointercancel', up);
          document.body.classList.remove('hk-resizing');
          if (t.hkW !== before) sizeChanged(t);
        }
        h.addEventListener('pointermove', mv); h.addEventListener('pointerup', up); h.addEventListener('pointercancel', up);
      });
      var tg = target(); if (tg) tg.appendChild(h);
    });
  }

  function DateInline(o) { this.api = o.api; }
  DateInline.isInline = true;
  DateInline.title = T('Datum');
  // 2.5 (P6-0): Inline-Formen anderer Clients beim Speichern erhalten (Editor.js entfernt sonst alles, was kein Inline-Werkzeug
  // erlaubt): span (Textfarbe hk-c-*, Erwaehnung hk-mention mit data-u), mark/code mit beliebiger Klasse (hk-bg-*, hk-math).
  // Das hkdate-Werkzeug steht in jeder Inline-Leiste - seine Regeln gelten so ueberall. Der Server prueft die Klassen genau.
  DateInline.sanitize = { time: { datetime: true, class: true }, span: { class: true, 'data-u': true }, mark: { class: true }, code: { class: true } };
  function openInlineSan() {                       // Marker/Inline-Code (vendor, erst nach loadVendor da): deren feste
    [window.Marker, window.InlineCode].forEach(function (C) {          // Klasse wuerde hk-bg-*/hk-math beim Speichern entfernen
      if (C && !C.hkSan) try { Object.defineProperty(C, 'sanitize', { configurable: true, get: function () { return { mark: { class: true }, code: { class: true } }; } }); C.hkSan = true; } catch (e) { /* alt */ }
    });
  }
  DateInline.prototype.render = function () {
    var b = el('button', 'ce-inline-tool hk-date-tool', '📅'); b.type = 'button'; b.title = T('Als Datum (z. B. „morgen“, „Freitag“, „12.10.“)'); return b;
  };
  DateInline.prototype.surround = function (range) {
    if (!range || !window.HKKeys) return;
    var d = HKKeys.parseDate(range.toString());
    if (!d) { HK.toast(T('Kein Datum erkannt – z. B. „morgen“, „Freitag“, „12.10.“, „in 3 Tagen“')); return; }
    var chip = HKKeys.dateChip(d, false);
    range.deleteContents(); range.insertNode(chip);
    var s = window.getSelection(), r = document.createRange(); r.setStartAfter(chip); r.collapse(true); s.removeAllRanges(); s.addRange(r);
  };
  DateInline.prototype.checkState = function () { return false; };

  // --- Eigene Werkzeuge: Toggle und Callout -------------------------------------
  var INLINE_SAN = { b: true, i: true, u: true, s: true, br: true, a: { href: true }, code: { class: true }, mark: { class: true }, time: { datetime: true, class: true },
                    span: { class: true, 'data-u': true } };     // 2.5 (P6-0): Inline-Farben, Erwaehnungen
  function editable(cls, html, ph) {
    var d = el('div', cls); d.contentEditable = roRole() ? 'false' : 'true'; d.innerHTML = html || ''; d.dataset.placeholder = ph; return d;
  }
  // Ausklappbar (Toggle) mit echten Bloecken im Inhalt (eigener Editor, wie Spalten)
  function ToggleTool(o) {
    var d = o.data || {};
    this.title = d.title || ''; this.open = d.open !== false;
    this.level = d.level === 1 || d.level === 2 || d.level === 3 ? d.level : 0;     // 2.5 (G10): Toggle-Ueberschrift H1-H3
    var ex = this.extra = {}; Object.keys(d).forEach(function (k) { if (['title', 'open', 'blocks', 'text', 'level'].indexOf(k) < 0) ex[k] = d[k]; });
    // Alte Toggles (nur Text) werden beim Oeffnen umgewandelt: Text -> erster Absatz
    this.blocks = Array.isArray(d.blocks) ? d.blocks : (d.text ? [{ type: 'paragraph', data: { text: d.text } }] : []);
    this.ed = null;
  }
  var TGL_OF = new WeakMap();                       // .tgl -> ToggleTool (static/keys.js: Toggle <-> Toggle-Ueberschrift)
  var TGL_IC = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg>';
  ToggleTool.toolbox = [{ title: T('Ausklappbar'), icon: TGL_IC },
    { title: T('Toggle-Überschrift 1'), icon: TGL_IC.replace('<path', '<text x="13" y="21" font-size="9" stroke="none" fill="currentColor">1</text><path'), data: { level: 1 } },
    { title: T('Toggle-Überschrift 2'), icon: TGL_IC.replace('<path', '<text x="13" y="21" font-size="9" stroke="none" fill="currentColor">2</text><path'), data: { level: 2 } },
    { title: T('Toggle-Überschrift 3'), icon: TGL_IC.replace('<path', '<text x="13" y="21" font-size="9" stroke="none" fill="currentColor">3</text><path'), data: { level: 3 } }];
  // Umwandeln (Block-Menue "Umwandeln in", Editor.js): Titel <-> Text anderer Bloecke (Ueberschrift <-> Toggle-Ueberschrift)
  var TGL_STASH = null;
  window.addEventListener('unhandledrejection', function (e) { if (e.reason && e.reason.hkKeep) e.preventDefault(); });   // gewollter Abbruch (s. u.)
  ToggleTool.conversionConfig = {
    // Editor.js nutzt export auch beim Verschmelzen (Ruecktaste am Titelanfang) und beim Umwandeln in Text/Ueberschrift:
    // beides wuerde den Inhalt verwerfen -> mit Inhalt verweigern (wie Cmd+/, static/keys.js); Ebene: Toggle-Ueberschrift 1-3
    export: function (d) {
      if (Array.isArray(d.blocks) && d.blocks.length) {
        HK.toast(T('Der Toggle hat Inhalt – erst ausräumen, dann umwandeln'));
        var er = new Error('toggle not empty'); er.hkKeep = true; throw er;
      }
      TGL_STASH = { blocks: d.blocks, open: d.open, at: Date.now() }; return d.title || '';
    },
    import: function (html) {
      var st = TGL_STASH && Date.now() - TGL_STASH.at < 1500 ? TGL_STASH : null; TGL_STASH = null;     // Toggle -> Toggle: Inhalt behalten
      return { title: html, open: st ? st.open !== false : true, blocks: st && Array.isArray(st.blocks) ? st.blocks : [] };
    }
  };
  // Bereinigung: nur der Titel (wie Inline-Text); der verschachtelte Inhalt bleibt unangetastet (true) - den bereinigt
  // der eigene Editor im Toggle je Block, und eine leere Regel wuerde alle Formatierung entfernen. Ohne Regel wandte
  // Editor.js die Inline-Regeln auf jedes Feld an: das Feld "code" eines Code-Blocks traf auf die Regel des Inline-Codes,
  // die Bereinigung brach ab und die ganze Seite liess sich nicht mehr speichern (Bughunt W01). Der Server bereinigt
  // den Titel zusaetzlich (Positivliste).
  ToggleTool.sanitize = { title: INLINE_SAN, blocks: true };
  ToggleTool.prototype.render = function () {
    var self = this, w = el('div', 'tgl' + (this.open ? ' open' : '') + (this.level ? ' tgl-h tgl-h' + this.level : '')), head = el('div', 'tgl-head');
    var btn = el('button', 'tgl-btn', '▸'); btn.type = 'button'; btn.contentEditable = 'false'; btn.setAttribute('aria-label', T('Auf- oder zuklappen'));
    this.t = editable('tgl-title', this.title, T('Ausklappbare Überschrift'));
    this.b = el('div', 'tgl-body'); isolate(this.b);
    btn.addEventListener('click', function () { w.classList.toggle('open'); self.ensure(); if (!S.loading) { S.dirtyBody = true; schedule(); } });
    this.t.addEventListener('keydown', function (e) {   // Enter im Titel -> aufklappen und in den Inhalt springen
      if (e.key !== 'Enter') return;
      e.preventDefault(); e.stopPropagation(); w.classList.add('open');
      var ed = self.ensure(); ed.isReady.then(function () { ed.caret.setToFirstBlock('start'); });
    });
    head.appendChild(btn); head.appendChild(this.t); w.appendChild(head); w.appendChild(this.b);
    TGL_OF.set(w, this);
    this.w = w; if (this.open) this.ensure();          // zugeklappt: Editor erst beim ersten Aufklappen (spart Ladezeit)
    return w;
  };
  ToggleTool.prototype.renderSettings = function () {
    var self = this; if (readOnly()) return [];
    var opts = [[0, T('Ausklappbar')], [1, T('Toggle-Überschrift 1')], [2, T('Toggle-Überschrift 2')], [3, T('Toggle-Überschrift 3')]];
    return opts.filter(function (o) { return o[0] !== self.level; }).map(function (o) {
      return { icon: TGL_IC, title: o[1], closeOnActivate: true, onActivate: function () { self.setLevel(o[0]); } };
    });
  };
  ToggleTool.prototype.setLevel = function (lv) {
    this.level = lv === 1 || lv === 2 || lv === 3 ? lv : 0;
    var w = this.w; w.classList.remove('tgl-h', 'tgl-h1', 'tgl-h2', 'tgl-h3');
    if (this.level) w.classList.add('tgl-h', 'tgl-h' + this.level);
    if (this.block && this.block.dispatchChange) this.block.dispatchChange();
    if (!S.loading) { S.dirtyBody = true; schedule(); }
  };
  ToggleTool.prototype.ensure = function () { if (!this.ed) this.ed = nestedEditor(this.b, this.blocks, T("Inhalt – '/' für Blöcke")); return this.ed; };
  // Seitenwechsel/Block entfernt: den inneren Editor abbauen (sonst bleiben seine document-Listener und damit der ganze
  // alte Inhalt im Speicher, Bughunt P01)
  ToggleTool.prototype.destroy = function () { if (this.ed) killEditor(this.ed); this.ed = null; };
  ToggleTool.prototype.save = function () {
    var self = this, res = Object.assign({}, this.extra, { title: this.t.innerHTML, open: this.w.classList.contains('open') });
    if (this.level) res.level = this.level;
    if (!this.ed) { res.blocks = this.blocks; return res; }
    return this.ed.isReady.then(function () { return self.ed.save(); }).then(function (o) { self.blocks = o.blocks; res.blocks = o.blocks; return res; });
  };

  var CALLOUT_EMOJI = ['💡', '⚠️', '✅', '❗', 'ℹ️', '🔥', '📌'];
  function CalloutTool(o) { this.data = o.data || {}; }
  CalloutTool.toolbox = { title: T('Hinweis'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M8 10h8M8 14h5"/></svg>' };
  CalloutTool.sanitize = { text: INLINE_SAN };
  CalloutTool.prototype.render = function () {
    var w = el('div', 'callout'), self = this;
    this.emoji = this.data.emoji || '💡';
    var e = el('button', 'callout-emoji', this.emoji); e.type = 'button'; e.contentEditable = 'false';
    e.title = T('Symbol wechseln'); e.setAttribute('aria-label', T('Symbol wechseln'));
    e.addEventListener('click', function () {
      self.emoji = CALLOUT_EMOJI[(CALLOUT_EMOJI.indexOf(self.emoji) + 1) % CALLOUT_EMOJI.length];
      e.textContent = self.emoji; w.dataset.kind = String(CALLOUT_EMOJI.indexOf(self.emoji));
      if (S.editor) { S.dirtyBody = true; schedule(); }
    });
    w.dataset.kind = String(Math.max(0, CALLOUT_EMOJI.indexOf(this.emoji)));
    this.t = editable('callout-text', this.data.text, T('Hinweis …'));
    w.appendChild(e); w.appendChild(this.t); return w;
  };
  CalloutTool.prototype.save = function () { return { emoji: this.emoji, text: this.t.innerHTML }; };

  // --- Vorlagen -------------------------------------------------------------------
  function H2(t) { return { type: 'header', data: { text: t, level: 2 } }; }
  function UL(items, style) { return { type: 'list', data: { style: style || 'unordered', meta: {}, items: items.map(function (x) { return { content: x, meta: style === 'checklist' ? { checked: false } : {}, items: [] }; }) } }; }
  function P(t) { return { type: 'paragraph', data: { text: t || '' } }; }
  var today = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric' });
  var BUILTIN = [
    { name: T('Meeting'), icon: '🗓️', title: function () { return T('Meeting') + ' ' + today.format(new Date()); }, blocks: [
      H2(T('Teilnehmer')), UL(['']), H2(T('Agenda')), UL([''], 'ordered'), H2(T('Notizen')), P(''), H2(T('Aufgaben')), UL([''], 'checklist')] },
    { name: T('Störung'), icon: '🚨', title: function () { return T('Störung') + ' ' + today.format(new Date()); }, blocks: [
      { type: 'callout', data: { emoji: '⚠️', text: '<b>' + T('Status:') + '</b> ' + T('offen') + ' · <b>' + T('Priorität:') + '</b> ' } },
      H2(T('Symptome')), P(''), H2(T('Betroffene Systeme')), UL(['']), H2(T('Zeitlinie')), UL(['']),
      H2(T('Ursache')), P(''), H2(T('Lösung')), P(''), H2(T('Nacharbeiten')), UL([''], 'checklist')] },
    { name: T('Kundenbesuch'), icon: '🤝', title: function () { return T('Kundenbesuch') + ' ' + today.format(new Date()); }, blocks: [
      H2(T('Kunde')), { type: 'table', data: { withHeadings: false, content: [[T('Firma'), ''], [T('Ansprechpartner'), ''], [T('Telefon'), ''], [T('Adresse'), '']] } },
      H2(T('Anlass')), P(''), H2(T('Ergebnisse')), UL(['']), H2(T('Nächste Schritte')), UL([''], 'checklist')] }
  ];
  function fromBuiltin(t, parentId) {
    return save().then(function () { return api('POST', '/api/notes', { title: t.title(), icon: t.icon, parent_id: parentId || null }); })
      .then(function (d) {
        return api('PATCH', '/api/notes/' + d.id, { body: JSON.stringify({ blocks: t.blocks }), format: 'blocks' })
          .then(function () { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList(); }).then(function () { return openPage(d.id); });
      })
      // Nr. 134/139: Fokus in den Titel (markiert) wie bei eigenen Vorlagen - sonst lag er auf <body>
      .then(function () { if (S.cur && !readOnly()) { $('pg-title').focus(); $('pg-title').select(); } })
      .catch(function (err) { HK.toast(T('Seite nicht angelegt: {err}', { err: err.message })); });
  }
  function fromTemplate(p, parentId) {
    return save().then(function () { return api('POST', '/api/notes/' + p.id + '/duplicate', { parent_id: parentId || null }); })
      .then(function (d) { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList().then(function () { return openPage(d.id); }); })
      .then(function () { $('pg-title').focus(); $('pg-title').select(); })
      .catch(function (err) { HK.toast(T('Seite nicht angelegt: {err}', { err: err.message })); });
  }
  // Menue "+ Neue Seite" offen und jemand tippt gleich los (wie ohne Vorlagen gewohnt): leere Seite mit diesem Titel
  // statt verschluckter Buchstaben (Bughunt 2, Variante von BUG-047). Leertaste waehlt weiter den markierten Eintrag.
  var NPM = null;
  document.addEventListener('keydown', function (e) {
    if (!NPM || e.ctrlKey || e.metaKey || e.altKey || e.isComposing || e.key.length !== 1 || e.key === ' ') return;
    if (NPM.anchor.getAttribute('aria-expanded') !== 'true' || !document.querySelector('.menu:not([hidden])')) { NPM = null; return; }
    var a = document.activeElement;
    if (a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
    e.preventDefault(); e.stopPropagation();
    var pid = NPM.parentId; NPM = null; HK.closeMenu(); newPage(pid, e.key);
  }, true);
  function newPageMenu(anchor, parentId) {
    NPM = { anchor: anchor, parentId: parentId };
    HK.openMenu(anchor, function (m) {
      m.appendChild(HK.menuItem(T('Leere Seite'), function () { newPage(parentId); }, { ic: 'file' }));
      m.appendChild(HK.menuItem(T('Datenbank'), function () { newDatabase(parentId); }, { ic: 'database', hint: T('Tabelle, Board …') }));
      if (!EMBED) m.appendChild(HK.menuItem(T('Importieren …'), function () { openImport({ parentId: parentId }); }, { ic: 'upload', hint: T('CSV, Markdown, Notion, Trilium') }));
      m.appendChild(HK.menuLabel(T('Vorlagen')));
      if (S.gal !== false && !EMBED) m.appendChild(HK.menuItem(T('Aus der Galerie …'), function () { openGallery(parentId); }, { ic: 'gallery', hint: T('fertige Vorlagen') }));
      BUILTIN.forEach(function (t) { m.appendChild(HK.menuItem(t.name, function () { fromBuiltin(t, parentId); }, { icon: t.icon })); });
      S.pages.filter(function (p) { return p.template && (byId(p.parent_id) || {}).kind !== 'database'; }).forEach(function (p) {   // Fix27 #6: Eintrags-Vorlagen gehoeren zur Datenbank
        m.appendChild(HK.menuItem(label(p), function () { fromTemplate(p, parentId); }, { icon: ti(p.icon) || '📄', hint: T('eigene') }));
      });
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(HK.menuItem(T('Vorlagen verwalten …'), function () { manageTemplates({ db: null, list: pageTemplates }); }, { ic: 'settings' }));
      m.appendChild(el('div', 'menu-hint', T('Eigene Vorlage: Seite öffnen → ⋯ → „Als Vorlage markieren“')));
    });
  }
  // --- Import (2.5, Paket 2; saga/importer.py): CSV -> Datenbank, Markdown/Obsidian -> Seiten ---------------------------
  // opts: {parentId} (neue Seiten/Datenbank darunter) oder {targetDb, schema} (Zeilen an eine bestehende Datenbank)
  var IMP_TYPES = ['text', 'number', 'select', 'multi_select', 'date', 'checkbox', 'url'];
  function impUpload(files, status) {
    var tok = null, i = 0;
    function next() {
      if (i >= files.length) return Promise.resolve(tok);
      var f = files[i], name = f.webkitRelativePath || f.relPath || f.name; i++;
      status(T('Hochladen … {n} von {total}', { n: i, total: files.length }));
      return fetch('/api/import/upload?name=' + encodeURIComponent(name) + (tok ? '&token=' + encodeURIComponent(tok) : '&replace=1'),   // neuer Dialog: alten wartenden Upload verwerfen
        { method: 'POST', credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/octet-stream' }, body: f })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status)); return d; }); })
        .then(function (d) { tok = d.token; return next(); });
    }
    return next();
  }
  function openImport(opts) {
    opts = opts || {};
    var tok = null, an = null, cfg = {}, cols = [], titleCol = 0, pollT = null;
    openModal(opts.targetDb ? T('Zeilen aus CSV hinzufügen') : T('Importieren'), function (body) {
      var dlg = $('pg-modal').firstElementChild; dlg.classList.add('hk-dialog-gal', 'imp-dialog');
      S.modalClose = function () {
        dlg.classList.remove('hk-dialog-gal', 'imp-dialog'); clearTimeout(pollT);
        if (tok && !S.impRun) api('DELETE', '/api/import/' + encodeURIComponent(tok)).catch(function () {});
      };
      var root = el('div', 'imp'); body.appendChild(root);
      var msg = el('p', 'imp-msg'); msg.setAttribute('role', 'status');
      function say(t, err) { msg.textContent = t || ''; msg.classList.toggle('is-err', !!err); }
      function pick() {
        root.textContent = ''; tok = null; an = null; S.impRun = null;
        var zone = el('div', 'imp-drop'); zone.tabIndex = 0;
        zone.appendChild(el('div', 'imp-drop-ic', '⇪'));
        zone.appendChild(el('p', 'imp-drop-t', opts.targetDb ? T('CSV-Datei hierher ziehen oder auswählen') : T('Datei oder Ordner hierher ziehen oder auswählen')));
        zone.appendChild(el('p', 'imp-hint', opts.targetDb ? T('CSV (Komma, Semikolon, Tab) – auch aus Excel.')
          : T('CSV (wird eine Datenbank), Markdown-Dateien, ein Markdown-/Obsidian-Ordner, ein ZIP davon, ein Notion-Export (ZIP, „Markdown & CSV“) oder Trilium (ZIP-Export oder Sicherung .db).')));
        var fi = el('input'); fi.type = 'file'; fi.className = 'imp-file'; fi.multiple = !opts.targetDb;
        fi.accept = opts.targetDb ? '.csv,.tsv,.txt,text/csv' : '.csv,.tsv,.txt,.md,.markdown,.zip,.db,.sqlite,text/csv,text/markdown,application/zip,image/*,application/pdf';
        var row = el('div', 'imp-btns'), b1 = el('button', 'btn btn-primary', T('Datei wählen …')); b1.type = 'button';
        b1.addEventListener('click', function () { fi.click(); }); row.appendChild(b1);
        if (!opts.targetDb) {
          var fd = el('input'); fd.type = 'file'; fd.className = 'imp-dir'; fd.webkitdirectory = true; fd.multiple = true; fd.hidden = true;
          var b2 = el('button', 'btn', T('Ordner wählen …')); b2.type = 'button'; b2.addEventListener('click', function () { fd.click(); });
          fd.addEventListener('change', function () { go([].slice.call(fd.files)); }); row.appendChild(b2); root.appendChild(fd);
        }
        fi.hidden = true; fi.addEventListener('change', function () { go([].slice.call(fi.files)); });
        zone.appendChild(row); root.appendChild(fi); root.appendChild(zone); root.appendChild(msg); say('');
        zone.addEventListener('dragover', function (e) { e.preventDefault(); zone.classList.add('on'); });
        zone.addEventListener('dragleave', function () { zone.classList.remove('on'); });
        zone.addEventListener('drop', function (e) { e.preventDefault(); zone.classList.remove('on'); go([].slice.call(e.dataTransfer.files || [])); });
      }
      function go(files) {
        files = files.filter(function (f) { var n = (f.webkitRelativePath || f.name); return !/(^|\/)\./.test(n); });
        if (!files.length) return;
        if (files.length > 2000) { say(T('Zu viele Dateien (höchstens {n}).', { n: 2000 }), true); return; }
        impUpload(files, say).then(function (t) { tok = t; return analyze(); }).catch(function (e) { say(e.message, true); });
      }
      function analyze() {
        say(T('Wird geprüft …'));
        return api('POST', '/api/import/' + encodeURIComponent(tok) + '/analyze', Object.assign({ kind: opts.targetDb ? 'csv' : undefined }, cfg)).then(function (d) {
          an = d;
          if (d.error) { say(d.error, true); return; }
          if (d.kind === 'csv') {
            titleCol = d.title_col;
            cols = d.columns.map(function (c) {
              var o = { index: c.index, name: c.name, type: c.guess, decimal: c.decimal, date_order: c.date_order };
              if (opts.targetDb) o.target = guessTarget(c);
              return o;
            });
            csvForm();
          } else if (d.kind === 'md') mdForm();
          else if (d.kind === 'notion') notionForm();
          else if (d.kind === 'trilium') triliumForm();
          else say(T('Dateityp nicht unterstützt'), true);
        }).catch(function (e) { say(e.message, true); });
      }
      function guessTarget(c) {
        if (c.index === an.title_col) return 'title';
        var p = (opts.schema && opts.schema.props || []).find(function (x) { return x.name.toLowerCase() === c.name.toLowerCase() && IMP_TYPES.concat(['relation']).indexOf(x.type) >= 0; });
        return p ? p.id : '';
      }
      function sel(cls, list, val, fn, label) {
        var s = el('select', 'hk-in ' + cls); if (label) s.setAttribute('aria-label', label);
        list.forEach(function (o) { var e = el('option', null, o[1]); e.value = o[0]; s.appendChild(e); });
        s.value = val == null ? '' : String(val); s.addEventListener('change', function () { fn(s.value); }); return s;
      }
      function csvForm() {
        root.textContent = '';
        var head = el('div', 'imp-head');
        head.appendChild(el('div', 'imp-sum', T('{n} Zeilen, {cols} Spalten', { n: an.rows, cols: an.columns.length })));
        var set = el('div', 'imp-set');
        set.appendChild(sel('imp-enc', [['utf-8', 'UTF-8'], ['utf-8-sig', 'UTF-8 (BOM)'], ['utf-16', 'UTF-16'], ['cp1252', 'Windows-1252'], ['latin-1', 'ISO-8859-1']],
          an.encoding, function (v) { cfg.encoding = v; analyze(); }, T('Kodierung')));
        set.appendChild(sel('imp-sep', [[',', T('Komma')], [';', T('Semikolon')], ['\t', T('Tabulator')], ['|', '|']], an.sep,
          function (v) { cfg.sep = v; analyze(); }, T('Trennzeichen')));
        var hl = el('label', 'imp-chk'), hc = el('input'); hc.type = 'checkbox'; hc.checked = an.header !== false;
        hc.addEventListener('change', function () { cfg.header = hc.checked; analyze(); });
        hl.appendChild(hc); hl.appendChild(document.createTextNode(' ' + T('Erste Zeile ist Kopfzeile'))); set.appendChild(hl);
        head.appendChild(set);
        var ti = null;
        if (!opts.targetDb) {
          ti = el('input', 'hk-in imp-title'); ti.type = 'text'; ti.maxLength = 200; ti.setAttribute('aria-label', T('Name der Datenbank'));
          ti.placeholder = T('Name der Datenbank'); ti.value = (an.path || '').split('/').pop().replace(/\.(csv|tsv|txt)$/i, '');
          head.appendChild(ti);
        }
        root.appendChild(head);
        (an.warnings || []).forEach(function (w) { root.appendChild(el('p', 'imp-warn', '⚠ ' + w)); });
        var wrap = el('div', 'imp-tbl-wrap'), tb = el('table', 'imp-tbl'), tr = el('tr'), tr2 = el('tr');
        cols.forEach(function (c) {
          var th = el('th'); th.appendChild(el('div', 'imp-cname', c.name));
          if (opts.targetDb) {
            var props = (opts.schema && opts.schema.props || []).filter(function (p) { return IMP_TYPES.concat(['relation']).indexOf(p.type) >= 0; });
            th.appendChild(sel('imp-target', [['', T('nicht übernehmen')], ['title', T('Titel (Name)')]].concat(props.map(function (p) { return [p.id, p.name]; })),
              c.target, function (v) { c.target = v; }, T('Ziel für Spalte {name}', { name: c.name })));
          } else {
            var rl = el('label', 'imp-tcol'), rb = el('input'); rb.type = 'radio'; rb.name = 'imp-tcol'; rb.checked = c.index === titleCol;
            rb.addEventListener('change', function () { if (rb.checked) { titleCol = c.index; syncSel(); } });
            rl.appendChild(rb); rl.appendChild(document.createTextNode(' ' + T('Titel'))); th.appendChild(rl);
            c.selEl = sel('imp-type', [['skip', T('nicht übernehmen')]].concat(IMP_TYPES.map(function (k) { return [k, TYPES[k][0]]; })),
              c.type, function (v) { c.type = v; count(); }, T('Typ für Spalte {name}', { name: c.name }));
            th.appendChild(c.selEl);
          }
          tr.appendChild(th);
        });
        function syncSel() { cols.forEach(function (c) { if (c.selEl) c.selEl.disabled = c.index === titleCol; }); count(); }
        var thead = el('thead'); thead.appendChild(tr); tb.appendChild(thead);
        var tbody = el('tbody');
        (an.preview || []).forEach(function (r) {
          var row = el('tr'); cols.forEach(function (c) { row.appendChild(el('td', null, r[c.index] || '')); }); tbody.appendChild(row);
        });
        tb.appendChild(tbody); wrap.appendChild(tb); root.appendChild(wrap);
        if (tr2.childNodes.length) thead.appendChild(tr2);
        var foot = el('div', 'imp-foot'), cnt = el('span', 'imp-hint');
        function count() {
          if (opts.targetDb) return;
          var n = cols.filter(function (c) { return c.type !== 'skip' && c.index !== titleCol; }).length;
          cnt.textContent = T('{n} von höchstens {max} Spalten', { n: n, max: an.limits.cols }); cnt.classList.toggle('is-err', n > an.limits.cols);
          runB.disabled = n > an.limits.cols;
        }
        var back = el('button', 'btn', T('Andere Datei')); back.type = 'button'; back.addEventListener('click', pick);
        var runB = el('button', 'btn btn-primary imp-run', T('Importieren')); runB.type = 'button';
        runB.addEventListener('click', function () {
          var b = { kind: 'csv', path: an.path, encoding: an.encoding, sep: an.sep, header: an.header !== false,
                    columns: cols.map(function (c) { return opts.targetDb ? { index: c.index, target: c.target || undefined, type: c.target ? undefined : 'skip' }
                                                                       : { index: c.index, type: c.index === titleCol ? 'title' : c.type, decimal: c.decimal, date_order: c.date_order }; }) };
          if (opts.targetDb) b.target_db = opts.targetDb; else { b.title_col = titleCol; b.title = ti.value.trim(); if (opts.parentId) b.parent_id = opts.parentId; }
          start(b);
        });
        foot.appendChild(cnt); foot.appendChild(back); foot.appendChild(runB); root.appendChild(foot); root.appendChild(msg);
        say(T('Erkannt: {enc}, Trennzeichen „{sep}“. Typen prüfen und bei Bedarf ändern.', { enc: an.encoding, sep: an.sep === '\t' ? 'Tab' : an.sep }));
        syncSel();
      }
      function mdForm() {
        root.textContent = '';
        var s = an.md || {};
        root.appendChild(el('div', 'imp-sum', T('{pages} Seiten, {folders} Ordner, {files} Bilder/Dateien', { pages: s.pages || 0, folders: s.folders || 0, files: s.files || 0 })));
        if (s.unresolved) root.appendChild(el('p', 'imp-warn', '⚠ ' + T('{n} Verweise lassen sich nicht auflösen (stehen im Bericht).', { n: s.unresolved })));
        (an.warnings || []).forEach(function (w) { root.appendChild(el('p', 'imp-warn', '⚠ ' + w)); });
        var ti = el('input', 'hk-in imp-title'); ti.type = 'text'; ti.maxLength = 200; ti.placeholder = T('Name der Sammelseite');
        ti.setAttribute('aria-label', T('Name der Sammelseite')); ti.value = s.title || ''; root.appendChild(ti);
        var o = { tags: true, props: true };
        [['tags', T('Tags übernehmen (Frontmatter „tags“)')], ['props', T('Übrige Frontmatter-Felder als ausklappbaren Block „Eigenschaften“')]].forEach(function (x) {
          var l = el('label', 'imp-chk'), cb = el('input'); cb.type = 'checkbox'; cb.checked = true;
          cb.addEventListener('change', function () { o[x[0]] = cb.checked; });
          l.appendChild(cb); l.appendChild(document.createTextNode(' ' + x[1])); root.appendChild(l);
        });
        var foot = el('div', 'imp-foot'), back = el('button', 'btn', T('Andere Datei')); back.type = 'button'; back.addEventListener('click', pick);
        var runB = el('button', 'btn btn-primary imp-run', T('Importieren')); runB.type = 'button';
        runB.addEventListener('click', function () { start({ kind: 'md', title: ti.value.trim(), tags: o.tags, props: o.props, parent_id: opts.parentId || undefined }); });
        foot.appendChild(back); foot.appendChild(runB); root.appendChild(foot); root.appendChild(msg); say('');
      }
      // Notion-Export: Zusammenfassung, je Datenbank die geratenen Spaltentypen (aenderbar), Name der Sammelseite
      var NOTION_TYPES = { text: T('Text'), number: T('Zahl'), select: T('Auswahl'), multi_select: T('Mehrfachauswahl'), status: T('Status'),
        date: T('Datum'), checkbox: T('Häkchen'), url: T('URL'), email: T('E-Mail'), phone: T('Telefon (Text)'), relation: T('Relation'),
        person: T('Person (als Text)'), files: T('Dateien'), fx: T('Formel/Rollup (Ergebnis als Text)'), skip: T('nicht übernehmen') };
      function notionForm() {
        root.textContent = '';
        var s = an.notion || {}, types = {};
        root.appendChild(el('div', 'imp-sum', T('Notion: {pages} Seiten, {dbs} Datenbanken ({rows} Einträge), {files} Dateien',
          { pages: s.pages || 0, dbs: s.databases || 0, rows: s.rows || 0, files: s.files || 0 })));
        (an.warnings || []).forEach(function (w) { root.appendChild(el('p', 'imp-warn', '⚠ ' + w)); });
        var ti = el('input', 'hk-in imp-title'); ti.type = 'text'; ti.maxLength = 200; ti.placeholder = T('Name der Sammelseite (leer: „Notion-Import“ mit Datum)');
        ti.setAttribute('aria-label', T('Name der Sammelseite')); root.appendChild(ti);
        (s.dbs || []).forEach(function (db) {
          var d = el('details', 'imp-grp imp-ndb'), sm = el('summary', null, '▦ ' + db.title + ' · ' + T('{n} Einträge', { n: db.rows }));
          d.appendChild(sm);
          var tb = el('table', 'imp-tbl imp-ntbl'), body = el('tbody');
          db.columns.forEach(function (c) {
            var tr = el('tr'), th = el('td', 'imp-cname', c.name), td = el('td');
            var opts = Object.keys(NOTION_TYPES).filter(function (k) { return k !== 'relation' || c.guess === 'relation'; });
            td.appendChild(sel('imp-ntype', opts.map(function (k) { return [k, NOTION_TYPES[k]]; }), c.guess, function (v) {
              (types[db.path] = types[db.path] || {})[c.index] = v;
            }, T('Typ für Spalte {name}', { name: c.name })));
            tr.appendChild(th); tr.appendChild(td); body.appendChild(tr);
          });
          tb.appendChild(body); d.appendChild(tb); root.appendChild(d);
        });
        root.appendChild(el('p', 'imp-hint', T('Formeln und Rollups exportiert Notion nur als Ergebnis – die Spalten lassen sich danach im Spaltenmenü „In Formel umwandeln“.')));
        var foot = el('div', 'imp-foot'), back = el('button', 'btn', T('Andere Datei')); back.type = 'button'; back.addEventListener('click', pick);
        var runB = el('button', 'btn btn-primary imp-run', T('Importieren')); runB.type = 'button';
        runB.addEventListener('click', function () { start({ kind: 'notion', title: ti.value.trim(), types: types, parent_id: opts.parentId || undefined }); });
        foot.appendChild(back); foot.appendChild(runB); root.appendChild(foot); root.appendChild(msg); say('');
      }
      // Trilium (ZIP-Export oder Sicherung .db): Zusammenfassung, Optionen wie Markdown, Passwortfeld nur, wenn die
      // Datenbank geschuetzte Notizen hat (das Passwort geht nur mit dem Lauf mit und wird nicht gespeichert)
      function triliumForm() {
        root.textContent = '';
        var s = an.trilium || {};
        root.appendChild(el('div', 'imp-sum', T('Trilium ({src}): {pages} Seiten, davon {code} Code-Notizen, {files} Bilder/Dateien, {clones} Klone',
          { src: s.source === 'db' ? T('Sicherung') : T('ZIP-Export'), pages: s.pages || 0, code: s.code || 0, files: s.files || 0, clones: s.clones || 0 })));
        if (s.unsupported) root.appendChild(el('p', 'imp-warn', '⚠ ' + T('{n} Notizen eines Typs, den Saga nicht darstellen kann (z. B. Canvas) – als Seite mit Hinweis.', { n: s.unsupported })));
        (an.warnings || []).forEach(function (w) { root.appendChild(el('p', 'imp-warn', '⚠ ' + w)); });
        var ti = el('input', 'hk-in imp-title'); ti.type = 'text'; ti.maxLength = 200; ti.placeholder = T('Name der Sammelseite (leer: „Trilium-Import“ mit Datum)');
        ti.setAttribute('aria-label', T('Name der Sammelseite')); ti.value = s.title || ''; root.appendChild(ti);
        var o = { tags: true, props: true };
        [['tags', T('Labels ohne Wert als Tags übernehmen')], ['props', T('Übrige Labels und Relationen als ausklappbaren Block „Eigenschaften“')]].forEach(function (x) {
          var l = el('label', 'imp-chk'), cb = el('input'); cb.type = 'checkbox'; cb.checked = true;
          cb.addEventListener('change', function () { o[x[0]] = cb.checked; });
          l.appendChild(cb); l.appendChild(document.createTextNode(' ' + x[1])); root.appendChild(l);
        });
        var pw = null;
        if (s.password) {
          var box = el('div', 'imp-grp imp-pw');
          box.appendChild(el('p', 'imp-hint', T('{n} geschützte Notizen gefunden. Mit dem Trilium-Passwort werden sie entschlüsselt übernommen, ohne Passwort übersprungen.', { n: s.protected })));
          var pl = el('label', 'imp-pwl', T('Trilium-Passwort (optional)'));
          pw = el('input', 'hk-in imp-pass'); pw.type = 'password'; pw.autocomplete = 'off'; pw.maxLength = 1024; pw.id = 'imp-pass';
          pl.htmlFor = 'imp-pass'; box.appendChild(pl); box.appendChild(pw);
          box.appendChild(el('p', 'imp-hint', T('Das Passwort wird nur für diesen Import benutzt und nicht gespeichert.')));
          root.appendChild(box);
        }
        var foot = el('div', 'imp-foot'), back = el('button', 'btn', T('Andere Datei')); back.type = 'button'; back.addEventListener('click', pick);
        var runB = el('button', 'btn btn-primary imp-run', T('Importieren')); runB.type = 'button';
        runB.addEventListener('click', function () {
          var b = { kind: 'trilium', title: ti.value.trim(), tags: o.tags, props: o.props, parent_id: opts.parentId || undefined };
          if (pw && pw.value) b.password = pw.value;
          start(b, function () { if (pw) pw.value = ''; });
        });
        foot.appendChild(back); foot.appendChild(runB); root.appendChild(foot); root.appendChild(msg); say('');
      }
      function start(b, after) {
        if (after) after();
        api('POST', '/api/import/' + encodeURIComponent(tok) + '/run', b).then(function (d) { S.impRun = d.run_id; progress(d.run_id); })
          .catch(function (e) { say(e.message, true); });
      }
      var PHASE = { analyze: T('Prüfen'), pages: T('Seiten anlegen'), files: T('Dateien übernehmen'), rows: T('Einträge anlegen'), content: T('Inhalte schreiben'), done: T('Fertig') };
      function progress(rid) {
        root.textContent = '';
        var bar = el('div', 'imp-bar'), fill = el('div', 'imp-fill'); bar.appendChild(fill);
        bar.setAttribute('role', 'progressbar'); bar.setAttribute('aria-valuemin', '0'); bar.setAttribute('aria-valuemax', '100');
        var lbl = el('p', 'imp-phase', T('Wartet …')), cancel = el('button', 'btn', T('Abbrechen')); cancel.type = 'button';
        cancel.addEventListener('click', function () { cancel.disabled = true; api('POST', '/api/import/runs/' + rid + '/cancel').catch(function () {}); });
        root.appendChild(lbl); root.appendChild(bar); root.appendChild(cancel); root.appendChild(msg); say('');
        function poll() {
          api('GET', '/api/import/runs/' + rid).then(function (r) {
            var st = r.step || {}, pc = st.total ? Math.round(100 * st.done / st.total) : (r.state === 'done' ? 100 : 5);
            fill.style.width = pc + '%'; bar.setAttribute('aria-valuenow', String(pc));
            lbl.textContent = r.state === 'queued' ? T('Wartet auf einen freien Platz …') : (PHASE[st.phase] || T('Läuft …')) + (st.total ? ' · ' + st.done + ' / ' + st.total : '');
            if (r.state === 'running' || r.state === 'queued') { pollT = setTimeout(poll, 1000); return; }
            S.impRun = null; tok = null; done(r);
          }).catch(function () { pollT = setTimeout(poll, 2000); });
        }
        poll();
      }
      function done(r) {
        root.textContent = '';
        var ok = r.state === 'done', c = (r.report || {}).counts || {};
        root.appendChild(el('h4', 'imp-done ' + (ok ? 'ok' : 'err'), ok ? T('Import abgeschlossen') : r.state === 'cancelled' ? T('Abgebrochen – Angelegtes liegt im Papierkorb.') : (r.error || T('Import fehlgeschlagen.'))));
        if (ok) root.appendChild(el('p', 'imp-sum', T('Angelegt: {pages} Seiten, {dbs} Datenbanken, {rows} Einträge, {files} Dateien. Nicht übernommen: {skipped}.',
          { pages: c.pages || 0, dbs: c.databases || 0, rows: c.rows || 0, files: c.files || 0, skipped: c.skipped || 0 })));
        ((r.report || {}).groups || []).forEach(function (g) {
          var d = el('details', 'imp-grp'), s = el('summary', null, g.text + ' (' + g.items.length + ')'); d.appendChild(s);
          var ul = el('ul'); g.items.slice(0, 200).forEach(function (x) { ul.appendChild(el('li', null, x.path || '–')); }); d.appendChild(ul); root.appendChild(d);
        });
        var foot = el('div', 'imp-foot');
        if (r.report && r.report.page) { var rb = el('button', 'btn', T('Bericht öffnen')); rb.type = 'button'; rb.addEventListener('click', function () { closeModal(); loadList().then(function () { openPage(r.report.page); }); }); foot.appendChild(rb); }
        var target = opts.targetDb || r.root;
        if (ok && target) {
          var ob = el('button', 'btn btn-primary imp-open', T('Öffnen')); ob.type = 'button';
          ob.addEventListener('click', function () { closeModal(); loadList().then(function () { if (opts.reload) opts.reload(); openPage(target); }); });
          foot.appendChild(ob);
        } else { var cb = el('button', 'btn', T('Schließen')); cb.type = 'button'; cb.addEventListener('click', closeModal); foot.appendChild(cb); }
        root.appendChild(foot);
        loadList().catch(function () {}); if (ok && opts.reload) opts.reload();
      }
      pick();
    });
  }
  HK.openImport = openImport;
  // --- Vorlagengalerie (2.5, saga/gallery.py): mitgelieferte Vorlagen als Kopie anlegen ------------------------------
  // S.gal: null = noch nicht gefragt, false = aus (Admin-Schalter oder aelterer Server: 404), sonst die Liste
  var GAL_CATS = [['', T('Alle')], ['personal', T('Persönlich')], ['work', T('Arbeit')], ['team', T('Team')]];
  var GAL_NEEDS = { calendar: T('Braucht einen verbundenen Kalender (CalDAV) – ohne ihn bleibt der Kalender-Block leer.'),
                    immich: T('Braucht ein verbundenes Immich.'), nextcloud: T('Braucht eine verknüpfte Nextcloud.'),
                    ai: T('Braucht den KI-Assistenten.') };
  function galLoad() {
    return api('GET', '/api/gallery').then(function (d) { S.gal = d.items || []; galShow(); return S.gal; },
      function (err) { if (err.status === 404) { S.gal = false; galShow(); return false; } throw err; });
  }
  function galShow() {
    var b = $('pg-empty-gal'); if (b) b.hidden = !S.gal || !S.gal.length || EMBED;
  }
  function galText(s) { return decodeHtml(String(s || '').replace(/<br\s*\/?>/gi, ' ').replace(/<[^>]*>/g, '')); }
  function galPreview(blocks, box) {
    (blocks || []).forEach(function (b) {
      var d = b.data || {}, n;
      switch (b.type) {
        case 'header': n = el('h' + Math.min(5, Math.max(2, (+d.level || 2) + 1)), 'gal-pv-h', galText(d.text)); break;
        case 'paragraph': n = el('p', null, galText(d.text)); if (!n.textContent) n = null; break;
        case 'quote': n = el('blockquote', null, galText(d.text)); break;
        case 'code': n = el('pre', null, String(d.code || '')); break;
        case 'delimiter': n = el('hr'); break;
        case 'callout': n = el('div', 'gal-pv-callout', (d.emoji || '💡') + ' ' + galText(d.text)); break;
        case 'list': case 'checklist':
          n = el(d.style === 'ordered' ? 'ol' : 'ul', d.style === 'checklist' || b.type === 'checklist' ? 'gal-pv-check' : null);
          (function add(items, ul) {
            (items || []).forEach(function (it) {
              var li = el('li', null, galText(typeof it === 'string' ? it : it.content || it.text));
              if (it && it.items && it.items.length) { var sub = el(ul.tagName.toLowerCase()); add(it.items, sub); li.appendChild(sub); }
              ul.appendChild(li);
            });
          })(d.items, n);
          break;
        case 'table':
          n = el('table', 'gal-pv-table');
          (d.content || []).forEach(function (row, i) {
            var tr = el('tr'); (row || []).forEach(function (c) { tr.appendChild(el(i === 0 && d.withHeadings ? 'th' : 'td', null, galText(c))); }); n.appendChild(tr);
          });
          break;
        case 'toggle':
          n = el('details', 'gal-pv-toggle'); n.appendChild(el('summary', null, galText(d.title))); galPreview(d.blocks, n); break;
        case 'columns':
          n = el('div', 'gal-pv-cols');
          (d.cols || []).forEach(function (c) { var col = el('div', 'gal-pv-col'); col.style.flex = String(c.w || 1); galPreview(c.blocks, col); n.appendChild(col); });
          break;
        case 'database': n = el('div', 'gal-pv-card', '🗃️ ' + ((d.db && d.db.title) || T('Datenbank'))); break;
        case 'tasks': n = el('div', 'gal-pv-card', '✓ ' + T('Aufgaben')); break;
        case 'calendar': n = el('div', 'gal-pv-card', '📅 ' + T('Kalender')); break;
        case 'embed': n = el('div', 'gal-pv-card', '🔗 ' + (d.title || d.source || T('Einbetten'))); break;
        case 'widget':
          n = el('div', 'gal-pv-card gal-pv-w', ({ clock: '🕒', countdown: '⏳', progress: '▰', metric: '#', quote: '❝' })[d.kind] || '▫');
          n.appendChild(el('span', null, ' ' + (d.title || ({ clock: T('Uhr'), countdown: T('Countdown'), progress: T('Fortschritt'), metric: T('Kennzahl'), quote: T('Zitat') })[d.kind] || '')));
          break;
        case 'buttons':
          n = el('div', 'gal-pv-btns');
          (d.buttons || []).forEach(function (x) { n.appendChild(el('span', 'nbtn', (x.icon ? x.icon + ' ' : '') + galText(x.label))); });
          break;
        default: n = null;
      }
      if (n) box.appendChild(n);
    });
  }
  // Fix27 #5: Suche ohne Umlaut-/Akzent-Unterschied ("buch" findet "Bücher", "cafe" findet "Café", "buecher" auch)
  function galFold(t) {
    t = String(t || '').toLowerCase().replace(/ß/g, 'ss').replace(/([aou])e/g, '$1');
    return t.normalize ? t.normalize('NFD').replace(/[\u0300-\u036f]/g, '') : t;
  }
  function openGallery(parentId) {
    var cat = HK.store('hk-gal-cat') || '', q = '', list = null, curFill = null;
    openModal(T('Vorlagengalerie'), function (body) {
      var dlg = $('pg-modal').firstElementChild; dlg.classList.add('hk-dialog-gal');
      S.modalClose = function () { dlg.classList.remove('hk-dialog-gal'); };
      var root = el('div', 'gal'); body.appendChild(root);
      function grid() {
        root.textContent = '';
        var bar = el('div', 'gal-bar'), srch = el('input', 'hk-in gal-q');
        srch.type = 'search'; srch.placeholder = T('Vorlagen durchsuchen …'); srch.setAttribute('aria-label', T('Vorlagen durchsuchen')); srch.value = q;
        var cats = el('div', 'gal-cats'); cats.setAttribute('role', 'group'); cats.setAttribute('aria-label', T('Kategorie'));
        GAL_CATS.forEach(function (c) {
          var b = el('button', 'chip chip-btn' + (cat === c[0] ? ' on' : ''), c[1]); b.type = 'button'; b.setAttribute('aria-pressed', String(cat === c[0]));
          b.addEventListener('click', function () { cat = c[0]; HK.store('hk-gal-cat', cat); grid(); });
          cats.appendChild(b);
        });
        bar.appendChild(srch); bar.appendChild(cats); root.appendChild(bar);
        var tiles = el('div', 'gal-grid'); tiles.setAttribute('role', 'list'); root.appendChild(tiles);
        function fill() {
          tiles.textContent = '';
          if (!list) { tiles.appendChild(el('p', 'nt-empty', T('Lädt …'))); return; }
          var ql = galFold(q.trim());
          var shown = list.filter(function (x) {
            return (!cat || x.category === cat) && (!ql || galFold(x.title + ' ' + x.desc + ' ' + x.contents.map(function (c) { return c.title; }).join(' ')).indexOf(ql) >= 0);
          });
          if (!shown.length) { tiles.appendChild(el('p', 'nt-empty', list.length ? T('Keine passende Vorlage.') : T('Keine Vorlagen vorhanden.'))); return; }
          shown.forEach(function (x) {
            var li = el('div', 'gal-cell'); li.setAttribute('role', 'listitem');
            var b = el('button', 'gal-tile'); b.type = 'button'; b.dataset.id = x.id;
            b.appendChild(el('span', 'gal-ic', x.icon)); var tx = el('span', 'gal-tx');
            tx.appendChild(el('span', 'gal-t', x.title)); tx.appendChild(el('span', 'gal-d', x.desc)); b.appendChild(tx);
            b.addEventListener('click', function () { detail(x.id); });
            li.appendChild(b); tiles.appendChild(li);
          });
        }
        // Pfeiltasten zwischen den Kacheln (Raster: oben/unten springt um eine Zeile)
        tiles.addEventListener('keydown', function (e) {
          var all = [].slice.call(tiles.querySelectorAll('.gal-tile')), i = all.indexOf(document.activeElement);
          if (i < 0 || ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].indexOf(e.key) < 0) return;
          var cols = Math.max(1, Math.round(tiles.clientWidth / Math.max(1, all[0].parentNode.offsetWidth)));
          var j = { ArrowLeft: i - 1, ArrowRight: i + 1, ArrowUp: i - cols, ArrowDown: i + cols, Home: 0, End: all.length - 1 }[e.key];
          if (j >= 0 && j < all.length) { e.preventDefault(); all[j].focus(); }
        });
        srch.addEventListener('input', function () { q = srch.value; fill(); });
        srch.addEventListener('keydown', function (e) {
          if (e.key === 'ArrowDown' || e.key === 'Enter') { var f = tiles.querySelector('.gal-tile'); if (f) { e.preventDefault(); if (e.key === 'Enter') f.click(); else f.focus(); } }
        });
        curFill = fill; fill(); setTimeout(function () { srch.focus(); }, 0);
      }
      function detail(id) {
        root.textContent = '';
        var back = el('button', 'linkbtn gal-back', '← ' + T('Alle Vorlagen')); back.type = 'button';
        back.addEventListener('click', function () { grid(); var t = root.querySelector('.gal-tile[data-id="' + id + '"]'); if (t) t.focus(); });
        root.appendChild(back);
        var box = el('div', 'gal-detail'); box.appendChild(el('p', 'nt-empty', T('Lädt …'))); root.appendChild(box);
        back.focus();
        api('GET', '/api/gallery/' + encodeURIComponent(id)).then(function (x) {
          box.textContent = '';
          var head = el('div', 'gal-head'); head.appendChild(el('span', 'gal-ic', x.icon));
          var ht = el('div'); ht.appendChild(el('h3', 'gal-h', x.title)); ht.appendChild(el('p', 'gal-d', x.desc)); head.appendChild(ht); box.appendChild(head);
          (x.needs || []).forEach(function (n) { if (GAL_NEEDS[n]) box.appendChild(el('p', 'menu-hint gal-need', 'ℹ️ ' + GAL_NEEDS[n])); });
          var side = el('div', 'gal-side'), pv = el('div', 'gal-pv');
          pv.setAttribute('aria-label', T('Vorschau')); pv.setAttribute('role', 'region');
          pv.appendChild(el('div', 'gal-pv-title', (x.preview.icon ? x.preview.icon + ' ' : '') + x.preview.title));
          galPreview(x.preview.blocks, pv);
          side.appendChild(el('div', 'gal-lbl', T('Enthält:')));
          var ul = el('ul', 'gal-contents');
          x.contents.forEach(function (c) {
            var li = el('li', null, (c.icon || (c.kind === 'database' ? '🗃️' : '📄')) + ' ' + c.title);
            if (c.example) li.appendChild(el('span', 'gal-ex', ' · ' + T('Beispiel')));
            ul.appendChild(li);
          });
          side.appendChild(ul);
          (x.databases || []).forEach(function (dbi) {
            var p = el('p', 'gal-dbi');
            p.appendChild(el('b', null, (dbi.icon || '🗃️') + ' ' + dbi.title + ': '));
            p.appendChild(document.createTextNode(dbi.props.map(function (pr) { return pr.name; }).join(', ') + ' · ' + T('Ansichten: {list}', { list: dbi.views.map(function (v) { return v.name; }).join(', ') })));
            side.appendChild(p);
          });
          var wrap = el('div', 'gal-body'); wrap.appendChild(pv); wrap.appendChild(side); box.appendChild(wrap);
          // Anlegen: mit Beispielen, unter ...
          var act = el('div', 'gal-act');
          var exl = el('label', 'gal-opt'), ex = el('input'); ex.type = 'checkbox'; ex.checked = true;
          exl.appendChild(ex); exl.appendChild(document.createTextNode(' ' + T('Mit Beispielen'))); act.appendChild(exl);
          var opts = [[null, T('Oberste Ebene')]];
          var cand = [parentId, S.cur && canEdit() && S.cur.kind !== 'database' && !remoteId(S.cur.id) ? S.cur.id : null];
          cand.forEach(function (pid) { var p = pid && anyById(pid); if (p && p.kind !== 'database' && !remoteId(pid) && !opts.some(function (o) { return o[0] === pid; })) opts.push([pid, (ti(p.icon) || '📄') + ' ' + label(p)]); });
          var sel = null;
          if (opts.length > 1) {
            var ul2 = el('label', 'gal-opt'); ul2.appendChild(document.createTextNode(T('Anlegen unter') + ' '));
            sel = el('select', 'flt-val'); opts.forEach(function (o, i) { var e = el('option', null, o[1]); e.value = String(i); sel.appendChild(e); });
            sel.value = parentId && opts[1] && opts[1][0] === parentId ? '1' : '0';
            ul2.appendChild(sel); act.appendChild(ul2);
          }
          if (S.cur && S.cur.id && !opts.some(function (o) { return o[0] === S.cur.id; }) && S.cur.kind !== 'database')   // Fix27 #16
            act.appendChild(el('p', 'gal-hint', remoteId(S.cur.id) ? T('Unter Seiten anderer Saga-Server geht das noch nicht – die Vorlage entsteht in deinen Seiten.')
              : T('Unter dieser Seite darfst du nichts anlegen – die Vorlage entsteht in deinen Seiten.')));
          var go = el('button', 'btn gal-use', T('Verwenden')); go.type = 'button';
          var wxBox = null;
          function use(place) {
            go.disabled = true;
            var pid = sel ? opts[+sel.value][0] : null, body = { parent_id: pid, examples: ex.checked };
            if (place) body.weather_place = place;
            save().then(function () { return api('POST', '/api/gallery/' + encodeURIComponent(id) + '/use', body); })
              .then(function (d) {
                closeModal(); if (pid) { S.open[pid] = true; saveOpen(); }
                return loadList().then(function () { return openPage(d.root); }).then(function () { HK.toast(T('Vorlage angelegt')); });
              })
              .catch(function (err) { go.disabled = false; if (wxBox) wxBox.querySelectorAll('button').forEach(function (b) { b.disabled = false; }); HK.toast(T('Vorlage nicht angelegt: {err}', { err: err.message })); });
          }
          // gal-fix: Wetter-Widget ohne Ort und Wetter eingeschaltet -> vor dem Anlegen nach dem Ort fragen (Ortssuche des
          // Servers wie im Widget-Editor; "Ueberspringen" legt das Widget wie bisher ohne Ort an)
          function askPlace() {
            go.hidden = true;
            wxBox = el('div', 'gal-wx'); wxBox.setAttribute('role', 'group'); wxBox.setAttribute('aria-label', T('Ort fürs Wetter'));
            wxBox.appendChild(el('p', 'gal-hint', '🌤️ ' + T('Die Vorlage enthält ein Wetter-Widget. Für welchen Ort?')));
            var qi = el('input', 'flt-val gal-wx-q'); qi.type = 'search'; qi.placeholder = T('Ort suchen …'); qi.maxLength = 80;
            qi.setAttribute('aria-label', T('Ort suchen …'));
            var sb = el('button', 'btn btn-sm', T('Suchen')); sb.type = 'button';
            var hits = el('div', 'wx-hits gal-wx-hits'); hits.setAttribute('role', 'listbox'); hits.setAttribute('aria-live', 'polite');
            var skip = el('button', 'linkbtn gal-wx-skip', T('Überspringen')); skip.type = 'button';
            var find = function () {
              var q = qi.value.trim(); if (q.length < 2) return;
              hits.textContent = '…';
              api('GET', '/api/widgets/geocode?q=' + encodeURIComponent(q)).then(function (r) {
                hits.textContent = '';
                (r.results || []).forEach(function (x) {
                  var b = el('button', 'menu-item', x.name + (x.admin && x.admin !== x.name ? ', ' + x.admin : '') + (x.country ? ' (' + x.country + ')' : ''));
                  b.type = 'button'; b.setAttribute('role', 'option');
                  b.addEventListener('click', function () { wxBox.querySelectorAll('button').forEach(function (y) { y.disabled = true; }); use({ place: x.name, lat: x.lat, lon: x.lon }); });
                  hits.appendChild(b);
                });
                if (!(r.results || []).length) hits.textContent = T('Kein Ort gefunden');
              }).catch(function (err) {
                hits.textContent = err && err.status === 429 ? T('Zu viele Anfragen – bitte kurz warten.') : T('Ortssuche nicht erreichbar');
              });
            };
            qi.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); find(); } });
            sb.addEventListener('click', find);
            skip.addEventListener('click', function () { skip.disabled = true; use(null); });
            var row = el('span', 'wx-q'); row.appendChild(qi); row.appendChild(sb);
            wxBox.appendChild(row); wxBox.appendChild(hits); wxBox.appendChild(skip);
            act.appendChild(wxBox); qi.focus();
          }
          go.addEventListener('click', function () { if (x.ask_weather && !wxBox) askPlace(); else use(null); });
          act.appendChild(go); box.appendChild(act);
        }).catch(function (err) { box.textContent = ''; box.appendChild(el('p', 'nt-empty', T('Vorlage nicht geladen: {err}', { err: err.message }))); });
      }
      grid();
      galLoad().then(function (l) {
        list = l || [];
        if (root.querySelector('.gal-grid')) curFill();
      }).catch(function (err) { list = []; HK.toast(T('Vorlagen nicht geladen: {err}', { err: err.message })); if (root.querySelector('.gal-grid')) curFill(); });
    });
  }

  function setTemplate(on) {
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, { template: on }).then(function () {
      S.cur.template = on; var p = byId(id); if (p) p.template = on; renderTree();
      HK.toast(on ? T('Als Vorlage markiert – erscheint unter „+ Neue Seite“') : T('Keine Vorlage mehr'));
    }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  }


  // 2.5 Vorlagen verwalten (vorher liessen sie sich nur anlegen): Liste mit Umbenennen (direkt im Feld), Bearbeiten, Duplizieren,
  // Standard fuer "+ Neu" (nur Datenbank), "Keine Vorlage mehr" und Papierkorb. o: { db: id|null, list: fn -> Promise<[{id,title,icon}]>,
  // dflt: fn -> id|null, setDflt: fn(id|null) -> Promise, changed: fn }
  function manageTemplates(o) {
    var items = [], body = null;
    function reload() { return o.list().then(function (l) { items = l || []; if (body) draw(); }); }
    function act(p) {
      return p.then(function () { if (o.changed) o.changed(); return reload(); })
        .catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
    }
    function draw() {
      body.textContent = '';
      if (!items.length) {
        body.appendChild(el('p', 'nt-empty', o.db ? T('Diese Datenbank hat noch keine Vorlagen.') : T('Noch keine eigenen Vorlagen.')));
        body.appendChild(el('p', 'menu-hint', T('Eine Vorlage ist ein Muster mit festem Inhalt und Werten – neue Einträge können daraus entstehen.')));   // D12
      }
      var ul = el('ul', 'tpl-list');
      items.forEach(function (t) {
        var li = el('li', 'tpl-item'), isD = !!(o.dflt && o.dflt() === t.id);
        li.appendChild(icoNode(t.icon, '📐', 'tpl-ic'));
        var name = el('input', 'tpl-name'); name.type = 'text'; name.maxLength = 200; name.value = t.title || ''; name.placeholder = T('Unbenannt');
        name.setAttribute('aria-label', T('Name der Vorlage'));
        name.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); name.blur(); } });
        name.addEventListener('change', function () {
          var v = name.value.trim(); if (v === (t.title || '')) return;
          act(api('PATCH', '/api/notes/' + t.id, { title: v }).then(function () { HK.toast(T('Gespeichert ✓')); return loadList(); }));   // D12: nicht still
        });
        li.appendChild(name);
        if (isD) li.appendChild(el('span', 'pg-badge', T('Standard')));
        var ed = el('button', 'btn tpl-edit', T('Bearbeiten')); ed.type = 'button';
        ed.addEventListener('click', function () { closeModal(); openPage(t.id); });
        li.appendChild(ed);
        var more = el('button', 'btn tpl-more', '⋯'); more.type = 'button'; more.title = T('Weitere Aktionen'); more.setAttribute('aria-label', T('Weitere Aktionen'));
        more.addEventListener('click', function () {
          HK.openMenu(more, function (m) {
            m.appendChild(HK.menuItem(T('Duplizieren'), function () {
              act(api('POST', '/api/notes/' + t.id + '/duplicate', { parent_id: o.db || t.parent_id || null, template: true,
                title: T('{name} (Kopie)', { name: t.title || T('Vorlage') }) }).then(function () { return loadList(); }));
            }, { ic: 'copy' }));
            if (o.setDflt) m.appendChild(HK.menuItem(isD ? T('Nicht mehr Standard') : T('Als Standard für „+ Neu“'), function () { act(o.setDflt(isD ? null : t.id)); }, { ic: 'star', on: isD }));
            m.appendChild(HK.menuItem(T('Keine Vorlage mehr'), function () {
              act(api('PATCH', '/api/notes/' + t.id, { template: false }).then(function () { return isD && o.setDflt ? o.setDflt(null) : null; })
                .then(function () { return loadList(); }));
            }, { ic: 'template', hintBelow: true, hint: o.db ? T('wird ein normaler Eintrag') : T('wird eine normale Seite') }));
            m.appendChild(el('div', 'menu-sep'));
            m.appendChild(HK.menuItem(T('In den Papierkorb'), function () {
              HK.ask({ title: T('Vorlage „{name}“ in den Papierkorb?', { name: t.title || T('Unbenannt') }),
                       text: T('Du kannst sie dort jederzeit wiederherstellen.'), ok: T('In den Papierkorb'), danger: true })
                .then(function (y) {
                  if (y) act(api('DELETE', '/api/notes/' + t.id).then(function () { return isD && o.setDflt ? o.setDflt(null) : null; }).then(function () { return loadList(); }));
                });
            }, { ic: 'trash', danger: true }));
          });
        });
        li.appendChild(more); ul.appendChild(li);
      });
      body.appendChild(ul);
      var add = el('button', 'btn btn-primary tpl-add', T('+ Neue Vorlage')); add.type = 'button';
      add.addEventListener('click', function () {
        save().then(function () { return api('POST', '/api/notes', { parent_id: o.db || null, title: T('Neue Vorlage'), cover: null }); })
          .then(function (d) { return api('PATCH', '/api/notes/' + d.id, { template: true }).then(function () { return d; }); })
          .then(function (d) { if (o.changed) o.changed(); closeModal(); return loadList().then(function () { return openPage(d.id); }); })
          .then(function () { if (S.cur && !readOnly()) { $('pg-title').focus(); $('pg-title').select(); } })
          .catch(function (err) { HK.toast(T('Vorlage nicht angelegt: {err}', { err: err.message })); });
      });
      body.appendChild(add);
    }
    openModal(o.db ? T('Vorlagen dieser Datenbank') : T('Eigene Vorlagen'), function (b) { body = b; body.appendChild(el('p', 'nt-empty', T('Lädt …'))); });
    reload().catch(function (err) { if (body) { body.textContent = ''; body.appendChild(el('p', 'nt-empty', err.message)); } });
  }
  function pageTemplates() {
    return loadList().then(function () {
      return S.pages.filter(function (p) { return p.template && (byId(p.parent_id) || {}).kind !== 'database'; })
        .map(function (p) { return { id: p.id, title: p.title, icon: p.icon, parent_id: p.parent_id }; });
    });
  }

  // --- Datenbanken: Tabellenansicht (Notion-Stil) ----------------------------------
  var TYPES = { text: [T('Text'), '≡'], number: [T('Zahl'), '#'], select: [T('Auswahl'), '◉'], multi_select: [T('Mehrfachauswahl'), '☰'],
                date: [T('Datum'), '▦'], checkbox: [T('Häkchen'), '☑'], url: [T('URL'), '🔗'] };
  var COLORS = ['gray', 'brown', 'orange', 'yellow', 'green', 'blue', 'purple', 'pink', 'red'];
  function rid() { return Math.random().toString(36).slice(2, 10); }
  var SG_ICON = { todo: '○', doing: '◐', done: '●' };
  function optChip(o) {                            // 2.5: Status-Option mit Gruppen-Symbol (○ ◐ ●)
    var s = el('span', 'opt opt-' + (o ? o.color : 'gray'), o ? o.name : '');
    if (o && SG_ICON[o.group]) { s.insertBefore(el('span', 'opt-sg', SG_ICON[o.group] + ' '), s.firstChild); s.classList.add('opt-st'); }
    return s;
  }
  var fDate2 = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric' });
  // --- Datenbanken: Ansichten, Filter, Board ---------------------------------------
  var OPS = {
    text: [['contains', T('enthält')], ['not_contains', T('enthält nicht')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]],
    number: [['eq', '='], ['gt', '>'], ['lt', '<'], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]],
    select: [['is', T('ist')], ['is_not', T('ist nicht')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]],
    multi_select: [['contains', T('enthält')], ['not_contains', T('enthält nicht')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]],
    date: [['eq', T('am')], ['before', T('vor')], ['after', T('nach')], ['today', T('ist heute')], ['this_week', T('ist diese Woche')], ['this_month', T('ist diesen Monat')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]],
    status: [['status_group', T('Status-Gruppe')]],
    checkbox: [['checked', T('angehakt')], ['unchecked', T('nicht angehakt')]]
  };
  OPS.url = OPS.text;
  OPS.calc = OPS.number;
  TYPES.calc = [T('Berechnet'), '∑'];
  OPS.relation = [['contains', T('enthält')], ['not_contains', T('enthält nicht')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]];
  TYPES.relation = [T('Relation'), '↗'];
  // 2.5 (Paket 1): Formel und Rollup - Werte rechnet der Server (saga/dbcalc.py), Typ des Ergebnisses in p.rtype
  TYPES.formula = [T('Formel'), 'ƒ']; TYPES.rollup = [T('Rollup'), '⤴'];
  OPS.list = OPS.relation;
  // 2.5 (Paket 1): Personen (Werte = Kennungen: Handle '~…' bzw. '@name@host'; Namen aus DB.people) und Dateien
  TYPES.person = [T('Person'), '👤']; TYPES.files = [T('Dateien'), '📎'];
  OPS.person = [['me', T('ist mir zugewiesen')], ['contains', T('enthält')], ['not_contains', T('enthält nicht')], ['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]];
  OPS.files = [['is_empty', T('ist leer')], ['not_empty', T('ist nicht leer')]];
  var PEOPLE = {};              // Kennung -> {name, avatar, me, remote, gone} (aus /rows bzw. Einzelzeile, gesammelt)
  function addPeople(pm) { if (pm && typeof pm === 'object') Object.keys(pm).forEach(function (k) { PEOPLE[k] = pm[k]; }); }
  function personEntry(ref) { return typeof ref === 'string' && Object.prototype.hasOwnProperty.call(PEOPLE, ref) ? PEOPLE[ref] : null; }   // nie Object.prototype ('toString')
  function personName(ref) { var e = personEntry(ref); return e && typeof e.name === 'string' ? e.name : ''; }
  function meRef() { var k = Object.keys(PEOPLE).find(function (x) { return PEOPLE[x] && PEOPLE[x].me; }); return k || null; }
  function personChips(refs) {
    var s = el('span', 'pp-chips');
    (refs || []).forEach(function (r) {
      var e = personEntry(r) || {}, c = el('span', 'pp-chip' + (e.gone ? ' pp-gone' : ''));
      var a = el('span', 'pp-av'); a.setAttribute('aria-hidden', 'true'); a.textContent = ((e.name || '?').trim()[0] || '?').toUpperCase();
      c.appendChild(e.avatar ? HK.avatarImg(a, e.avatar, 18) : a);
      c.appendChild(el('span', 'pp-n', e.name || T('Unbekannte Person'))); c.title = e.name || '';
      s.appendChild(c);
    });
    return s;
  }
  function fileSize(n) { return typeof n !== 'number' ? '' : n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (Math.round(n / 104857.6) / 10) + ' MB'; }
  function fileChips(list, clickable) {
    var s = el('span', 'fl-chips');
    (list || []).forEach(function (f) {
      if (!f || typeof f.url !== 'string') return;
      var a = el(clickable ? 'a' : 'span', 'fl-chip' + (f.image ? ' fl-img' : ''));
      if (clickable) { a.href = f.url; a.target = '_blank'; a.rel = 'noopener'; a.addEventListener('click', function (e) { e.stopPropagation(); }); }
      if (f.image) { var im = el('img'); im.loading = 'lazy'; im.alt = ''; im.src = thumb(f.url, 160); a.appendChild(im); }
      else a.appendChild(el('span', 'fl-ic', '📄'));
      a.appendChild(el('span', 'fl-n', f.name || T('Datei')));
      a.title = (f.name || '') + (f.size ? ' (' + fileSize(f.size) + ')' : '');
      s.appendChild(a);
    });
    return s;
  }
  // Filter-Bedingungen einer Spalte: Formel/Rollup wie ihr Ergebnistyp
  function opsOf(p) {
    var t = p ? (isFx(p) ? ({ number: 'number', checkbox: 'checkbox', date: 'date', list: 'list' }[p.rtype] || 'text') : p.type) : 'text';
    if (p && p.type === 'select' && p.status === true) return OPS.status.concat(OPS.select);     // 2.5: Status zuerst nach Gruppe
    return OPS[t] || OPS.text;
  }
  // Wert-Eingabe eines Filters bzw. einer Farbregel (2.5): Status-Gruppe, Anzahl Tage, Datum oder "heute ± N"
  function fltValInput(p, f, onSel, onText) {
    var val;
    if (f.op === 'status_group') {
      val = el('select', 'flt-val'); [['', T('– wählen –')]].concat(SG_NAMES).forEach(function (o) { var x = el('option', null, o[1]); x.value = o[0]; val.appendChild(x); });
      val.value = f.value || ''; val.addEventListener('change', function () { onSel(val.value); }); return val;
    }
    if (f.op === 'next_days' || f.op === 'past_days') {
      val = el('input', 'flt-val flt-days'); val.type = 'number'; val.min = '1'; val.max = '366'; val.value = f.value || ''; val.placeholder = '7';
      liveText(val, function (x) { onText(String(x).trim()); }); return val;
    }
    if (f.op === 'on_or_before' || f.op === 'on_or_after') {
      val = el('select', 'flt-val'); var cur = f.value || '', opts = [['', T('– wählen –')], ['today', T('heute')], ['today-1', T('gestern')], ['today+1', T('morgen')],
        ['today+7', T('in einer Woche')], ['today-7', T('vor einer Woche')], ['@date', T('Datum …')]];
      opts.forEach(function (o) { var x = el('option', null, o[1]); x.value = o[0]; val.appendChild(x); });
      var isDay = /^[0-9]{4}-/.test(cur), di = el('input', 'flt-val'); di.type = 'date'; di.value = isDay ? cur : ''; di.hidden = !isDay;
      if (!isDay && cur && !opts.some(function (o) { return o[0] === cur; })) { var x2 = el('option', null, cur); x2.value = cur; val.insertBefore(x2, val.lastChild); }
      val.value = isDay ? '@date' : cur;
      val.addEventListener('change', function () { if (val.value === '@date') { di.hidden = false; di.focus(); } else { di.hidden = true; onSel(val.value); } });
      di.addEventListener('change', function () { if (di.value) onSel(di.value); });
      var w = el('span', 'flt-pair'); w.appendChild(val); w.appendChild(di); return w;
    }
    return null;
  }
  var FX_ERR = { syntax: T('Formel fehlerhaft'), type: T('Typ passt nicht'), num: T('Rechenfehler (z. B. Division durch 0)'), len: T('Ergebnis zu lang'),
    budget: T('Formel zu aufwendig'), time: T('Zeitlimit erreicht – Wert nicht berechnet'), arg: T('Ungültiges Argument'), ref: T('Verweis auf fehlende Eigenschaft'),
    date: T('Ungültiges Datum'), cycle: T('Formeln verweisen im Kreis aufeinander') };
  var ROLLUP_NAMES = null;     // in makeDbView aus CALC_NAMES + "Original anzeigen"
  function relRows(target) { return allPages().filter(function (p) { return p.parent_id === target && !p.template; }); }   // Fix27 #6: ohne Eintrags-Vorlagen
  function relChips(ids, clickable) {           // verknuepfte Eintraege als Marken; Klick oeffnet den Eintrag
    var s = el('span', 'rel-chips');
    (ids || []).forEach(function (id) {
      var p = byId(id); if (!p) return;
      var c = el(clickable ? 'button' : 'span', 'rel-chip'); if (clickable) c.type = 'button';
      if (p.icon) c.appendChild(icoNode(p.icon, '', 'rel-ic'));
      c.appendChild(document.createTextNode(label(p)));
      if (clickable) c.addEventListener('click', function (e) { e.stopPropagation(); openPage(id); });
      s.appendChild(c);
    });
    return s;
  }
  var NOVALUE = { is_empty: 1, not_empty: 1, checked: 1, unchecked: 1, today: 1, this_week: 1, this_month: 1,
    yesterday: 1, tomorrow: 1, last_week: 1, next_week: 1, last_month: 1, next_month: 1, this_year: 1, overdue: 1, me: 1 };
  // --- Datum (2.5, Paket 5): Tagesnummern, Datum mit Uhrzeit/Zeitraum, relative Filter, Status-Gruppen ---------------
  // GENAU wie saga/dbquery.py (date_parts, rel_date, status_group) - Paritaet: tools/dbquery_vectors.mjs
  function relOp(op) { return { today: 1, this_week: 1, this_month: 1, yesterday: 1, tomorrow: 1, last_week: 1, next_week: 1, last_month: 1, next_month: 1, this_year: 1, overdue: 1 }[op] === 1; }
  function dayNum(y, m, d) { var t = new Date(0); t.setUTCFullYear(y, m - 1, d); return Math.round(t.getTime() / 864e5); }   // Tage seit 1970-01-01 (auch Monat/Tag ueberlaufend)
  function dayIso(n) { var t = new Date(n * 864e5); return String(t.getUTCFullYear()).padStart(4, '0') + '-' + String(t.getUTCMonth() + 1).padStart(2, '0') + '-' + String(t.getUTCDate()).padStart(2, '0'); }
  function relDay(s) {                             // wie bisher: new Date(JJJJ, MM-1, TT) lokal -> Tagesnummer oder null
    var x = new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
    return isNaN(x) ? null : dayNum(x.getFullYear(), x.getMonth() + 1, x.getDate());
  }
  function dtPart(s) {                             // 'JJJJ-MM-TT' | 'JJJJ-MM-TTTHH:MM+hh:mm' -> [tag lokal, schluessel lokal] | null
    var m = /^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2})(Z|[+-][0-9]{2}:[0-9]{2}))?$/.exec(s);
    if (!m) return null;
    var y = +m[1], mo = +m[2], d = +m[3];
    if (!(y >= 1 && y <= 9999 && mo >= 1 && mo <= 12 && d >= 1 && d <= 31) || (m[4] !== undefined && !(y >= 1900 && y <= 9998))) return null;
    var leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
    if (d > [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1]) return null;
    if (m[4] === undefined) return [dayNum(y, mo, d), s];
    var hh = +m[4], mi = +m[5], off = m[6], oh = off === 'Z' ? 0 : +off.slice(1, 3), om = off === 'Z' ? 0 : +off.slice(4, 6);
    if (hh > 23 || mi > 59 || oh > 18 || om > 59) return null;
    var sg = off[0] === '-' ? -1 : 1, loc = new Date((dayNum(y, mo, d) * 1440 + hh * 60 + mi - sg * (oh * 60 + om)) * 60000);
    var p2 = function (x) { return String(x).padStart(2, '0'); };
    return [dayNum(loc.getFullYear(), loc.getMonth() + 1, loc.getDate()),
      String(loc.getFullYear()).padStart(4, '0') + '-' + p2(loc.getMonth() + 1) + '-' + p2(loc.getDate()) + 'T' + p2(loc.getHours()) + ':' + p2(loc.getMinutes())];
  }
  function dateParts(v) {                          // neuer Wert (Uhrzeit/Zeitraum) -> [starttag, endtag, startschluessel, endschluessel] | null
    if (typeof v !== 'string' || v.length <= 10) return null;
    var ps = v.split('/');
    if (ps.length > 2 || (ps.length === 1 && v.indexOf('T') < 0)) return null;
    var a = dtPart(ps[0]), b = ps.length === 2 ? dtPart(ps[1]) : a;
    return a && b ? [a[0], b[0], a[1], b[1]] : null;
  }
  function daySpan(v) { var dp = dateParts(v); if (dp) return [dp[0], dp[1]]; var x = relDay(String(v || '')); return x == null ? null : [x, x]; }
  function relDate(op, iso, fv) {                  // relative Datumsfilter wie in Notion ("diese Woche" = Mo-So); Zeitraum: beruehrt das Fenster
    var n = new Date(), t0 = dayNum(n.getFullYear(), n.getMonth() + 1, n.getDate()), sp = daySpan(iso), a, b, k;
    if (op === 'next_days' || op === 'past_days' || op === 'on_or_before' || op === 'on_or_after') {
      var s = typeof fv === 'string' ? fv : '';
      if (op === 'next_days' || op === 'past_days') {
        if (!/^[0-9]{1,3}$/.test(s) || +s < 1 || +s > 366) return true;     // unvollstaendig: zaehlt nicht
        k = +s; if (op === 'next_days') { a = t0; b = t0 + k; } else { a = t0 - k + 1; b = t0 + 1; }
        return !!sp && sp[0] < b && sp[1] >= a;
      }
      var m = /^today(?:([+-])([0-9]{1,4}))?$/.exec(s), ref;
      if (m) ref = t0 + (m[1] === undefined ? 0 : (m[1] === '+' ? 1 : -1) * +m[2]);
      else if (/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(s)) { ref = relDay(s); if (ref == null) return true; }
      else return true;
      return !!sp && (op === 'on_or_before' ? sp[0] <= ref : sp[1] >= ref);
    }
    if (op === 'overdue') return !!sp && sp[1] < t0;
    var y = n.getFullYear(), mo = n.getMonth() + 1;
    if (op === 'this_month' || op === 'last_month' || op === 'next_month') {
      k = op === 'this_month' ? 0 : op === 'last_month' ? -1 : 1; a = dayNum(y, mo + k, 1); b = dayNum(y, mo + k + 1, 1);
    } else if (op === 'this_year') { a = dayNum(y, 1, 1); b = dayNum(y + 1, 1, 1); }
    else if (op === 'this_week' || op === 'last_week' || op === 'next_week') {
      a = t0 - (n.getDay() + 6) % 7 + (op === 'last_week' ? -7 : op === 'next_week' ? 7 : 0); b = a + 7;
    } else { a = t0 + (op === 'yesterday' ? -1 : op === 'tomorrow' ? 1 : 0); b = a + 1; }
    return !!sp && sp[0] < b && sp[1] >= a;
  }
  function relIncomplete(op, fv) {                 // Wert von next_days/past_days/on_or_before/on_or_after unvollstaendig?
    var s = typeof fv === 'string' ? fv : '';
    if (op === 'next_days' || op === 'past_days') return !/^[0-9]{1,3}$/.test(s) || +s < 1 || +s > 366;
    if (/^today(?:[+-][0-9]{1,4})?$/.test(s)) return false;
    return !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(s) || relDay(s) == null;
  }
  function isStatus(p) { return !!p && p.type === 'select' && p.status === true; }
  function statusGroup(p, v) {                     // Gruppe der Option (ohne Angabe: todo) | null
    if (!isStatus(p)) return null;
    var os = Array.isArray(p.options) ? p.options : [];
    for (var i = 0; i < os.length; i++) {
      var o = os[i];
      if (o && typeof o === 'object' && !Array.isArray(o) && o.id === v) return ['todo', 'doing', 'done'].indexOf(o.group) >= 0 ? o.group : 'todo';
    }
    return null;
  }
  var TITLE_PROP = { id: 'title', name: T('Name'), type: 'text' };
  var VIEW_ICON = { table: 'table', board: 'board', list: 'list', gallery: 'gallery', calendar: 'calendar', chart: 'chart', timeline: 'timeline' };
  // Design-Runde VD-18: Eigenschaftstypen als Linien-Symbole (static/icons.js) - Datum = Kalenderblatt, nicht mehr wie
  // die Tabellenansicht; Status ist eine Auswahl mit p.status
  var TYPE_IC = { text: 'text', number: 'hash', select: 'select', multi_select: 'tag', date: 'calendar', checkbox: 'checkbox', url: 'link',
                 calc: 'sigma', relation: 'relation', formula: 'function', rollup: 'rollup', person: 'user', files: 'paperclip',
                 created: 'clock', edited: 'edit', title: 'type' };
  function typeIc(p) { var t = typeof p === 'string' ? p : p && p.type; return 'i:' + (p && p.status && t === 'select' ? 'status' : TYPE_IC[t] || 'text'); }
  function typeIcEl(p, cls) { return HK.iconBox(typeIc(p), cls || 'db-ticon', 14); }
  function withTypeIc(cls, p, text) { var s = el('span', cls); s.appendChild(typeIcEl(p)); s.appendChild(document.createTextNode(' ' + text)); return s; }
  // Automatische Eigenschaften (nur lesbar) und Zahlen-Darstellung
  TYPES.created = [T('Erstellt am'), '⏱']; TYPES.edited = [T('Zuletzt bearbeitet'), '✎'];
  var AUTO = { created: 'created', edited: 'updated' };
  OPS.created = OPS.edited = [['after', T('nach')], ['before', T('vor')], ['eq', T('am')], ['today', T('ist heute')], ['this_week', T('ist diese Woche')], ['this_month', T('ist diesen Monat')]];
  // 2.5 (Paket 5, relfilter1): weitere relative Datumsfilter (auch fuer bedingte Farben)
  var REL_MORE = [['yesterday', T('ist gestern')], ['tomorrow', T('ist morgen')], ['last_week', T('ist letzte Woche')], ['next_week', T('ist nächste Woche')],
    ['last_month', T('ist letzten Monat')], ['next_month', T('ist nächsten Monat')], ['this_year', T('ist dieses Jahr')], ['overdue', T('ist überfällig')],
    ['next_days', T('in den nächsten … Tagen')], ['past_days', T('in den letzten … Tagen')], ['on_or_before', T('am oder vor')], ['on_or_after', T('am oder nach')]];
  OPS.date = OPS.date.slice(0, 6).concat(REL_MORE, OPS.date.slice(6));
  OPS.created = OPS.created.concat(REL_MORE.filter(function (o) { return o[0] !== 'overdue'; }));
  var SG_NAMES = [['open', T('offen (nicht erledigt)')], ['done', T('erledigt')], ['todo', T('zu erledigen')], ['doing', T('in Arbeit')]];
  function propValue(p, r) { return p.type === 'calc' ? calcValue2(p, r) : AUTO[p.type] ? r[AUTO[p.type]] : (r.props || {})[p.id]; }
  function isFx(p) { return !!p && (p.type === 'formula' || p.type === 'rollup'); }
  function numLike(p) { return !!p && (p.type === 'number' || p.type === 'calc' || (isFx(p) && p.rtype === 'number')); }
  // Gruppieren (Board/Tabelle/Liste): Auswahl oder Formel/Rollup mit Ergebnis Zahl/Text/Haekchen/Datum (Gruppen nur lesend)
  function groupable(p) { return !!p && (p.type === 'select' || p.type === 'person' || (isFx(p) && ['number', 'text', 'checkbox', 'date'].indexOf(p.rtype) >= 0)); }
  // Wochentagsnamen aller Sprachen -> 0 (Montag) .. 6 - wie saga/formula.py WEEKDAY_INDEX (Gruppen nach formatDate "dddd")
  function weekdayIndex() {
    if (weekdayIndex.m) return weekdayIndex.m;
    var m = {}, own = Object.prototype.hasOwnProperty;
    [['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'],
     ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
     ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'],
     ['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'],
     ['วันจันทร์', 'วันอังคาร', 'วันพุธ', 'วันพฤหัสบดี', 'วันศุกร์', 'วันเสาร์', 'วันอาทิตย์', 'จ.', 'อ.', 'พ.', 'พฤ.', 'ศ.', 'ส.', 'อา.']
    ].forEach(function (a) { a.forEach(function (n, i) { if (!own.call(m, n)) m[n] = i % 7; }); });
    return (weekdayIndex.m = m);
  }
  // Gruppen nach vorkommenden Werten einer Formel/eines Rollups - GENAU wie saga/dbquery.py value_groups:
  // [{none: true, rows: leere}, {v: wert, rows}, ...]; Haekchen nein/ja; Zahlen aufsteigend (keine Zahl zuletzt); Text nach
  // Wochentag, wenn ALLE Werte Wochentagsnamen sind, sonst nach UTF-16-Codeeinheiten
  function valueGroups(rows, g) {
    var rt = g.rtype, empty = [], order = [], buckets = {}, own = Object.prototype.hasOwnProperty, W = weekdayIndex();
    rows.forEach(function (r) {
      var v = (r.props || {})[g.id];
      if (rt === 'checkbox') v = v === true;
      else if (v == null || v === '') { empty.push(r); return; }
      var k = typeof v + ':' + String(v);
      if (!own.call(buckets, k)) { buckets[k] = { v: v, rows: [] }; order.push(k); }
      buckets[k].rows.push(r);
    });
    var vals = order.map(function (k) { return buckets[k].v; }), idx = order.map(function (k, i) { return i; }), key;
    if (rt === 'number') key = function (v) { var x = Number(v); return isNaN(x) ? [1, 0] : [0, x]; };
    else if (rt === 'checkbox') key = function (v) { return [0, v === true ? 1 : 0]; };
    else if (vals.length && vals.every(function (v) { return typeof v === 'string' && own.call(W, v); })) key = function (v) { return [0, W[v]]; };
    else key = function (v) { return [0, String(v)]; };
    idx.sort(function (a, b) {
      var x = key(vals[a]), y = key(vals[b]);
      if (x[0] !== y[0]) return x[0] - y[0];
      return x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : a - b;
    });
    return [{ none: true, rows: empty }].concat(idx.map(function (i) { return { v: vals[i], rows: buckets[order[i]].rows }; }));
  }
  // Spalten/Gruppen nach g: [{o: Option | {id, fx, v} | null, rows}] - erst "Ohne <Spalte>", dann Optionen bzw. Werte
  // Gruppen nach Personen (je Kombination) - GENAU wie saga/dbquery.py person_groups: Namen klein mit ", " (UTF-16), dann Kennung
  function personGroups(rows, g) {
    var empty = [], order = [], buckets = {}, own = Object.prototype.hasOwnProperty;
    rows.forEach(function (r) {
      var v = (r.props || {})[g.id], refs = Array.isArray(v) ? v.filter(function (x) { return typeof x === 'string'; }) : [];
      if (!refs.length) { empty.push(r); return; }
      var k = refs.join(',');
      if (!own.call(buckets, k)) { buckets[k] = { n: refs.map(personName).join(', ').toLowerCase(), refs: refs, rows: [] }; order.push(k); }
      buckets[k].rows.push(r);
    });
    order.sort(function (a, b) { var x = buckets[a].n, y = buckets[b].n; return x < y ? -1 : x > y ? 1 : (a < b ? -1 : a > b ? 1 : 0); });
    return [{ none: true, rows: empty }].concat(order.map(function (k) { return { k: k, refs: buckets[k].refs, rows: buckets[k].rows }; }));
  }
  function groupCols(rows, g, byStatus) {
    if (byStatus && isStatus(g)) {                 // 2.5: nach Status-Gruppe (Zu erledigen / In Arbeit / Erledigt)
      var SG = { todo: [T('Zu erledigen'), 'gray'], doing: [T('In Arbeit'), 'blue'], done: [T('Erledigt'), 'green'] };
      return [{ o: null, rows: rows.filter(function (r) { return statusGroup(g, r.props[g.id]) === null; }) }].concat(['todo', 'doing', 'done'].map(function (k) {
        return { o: { id: k, sg: true, group: k, name: SG[k][0], color: SG[k][1] }, rows: rows.filter(function (r) { return statusGroup(g, r.props[g.id]) === k; }) };
      }));
    }
    if (g.type === 'person') {
      return personGroups(rows, g).map(function (c) { return { o: c.none ? null : { id: c.k, fx: true, person: c.refs, name: c.refs.map(personName).join(', '), color: 'gray' }, rows: c.rows }; });
    }
    if (g.type !== 'select') {
      return valueGroups(rows, g).map(function (c) { return { o: c.none ? null : { id: String(c.v), fx: true, v: c.v, name: String(c.v), color: 'gray' }, rows: c.rows }; });
    }
    var known = {}; (g.options || []).forEach(function (o) { known[o.id] = 1; });
    return [{ o: null, rows: rows.filter(function (r) { return !known[r.props[g.id]]; }) }].concat((g.options || []).map(function (o) {
      return { o: o, rows: rows.filter(function (r) { return r.props[g.id] === o.id; }) };
    }));
  }
  // Werte einer Spalte fuer die Fusszeile (calcValue) und fuer Widgets (calcNum; der Server rechnet gleich:
  // saga/page_widgets.aggregate, gemeinsame Testvektoren tests/widget_vectors.json)
  function calcVals(p, rows) {
    var vals = rows.map(function (r) { var v = p ? propValue(p, r) : r.title; if (p && AUTO[p.type] && v) v = isoDay(v); return v; });
    var nums = vals.filter(function (v) { return typeof v === 'number' || (typeof v === 'string' && v.trim() !== '' && !isNaN(Number(v))); }).map(Number);
    return { vals: vals, nums: nums };
  }
  // Zahl statt Text (null = "–"): count, checked, pct_checked (ganze %), sum/avg/min/max (auf 2 Stellen) - wie calcValue
  function calcNum(op, p, rows) {
    var cv = calcVals(p, rows), vals = cv.vals, nums = cv.nums, n = vals.length;
    var r2 = function (x) { x = Math.round(x * 100) / 100; return isFinite(x) ? x : null; };
    var s = function () { return nums.reduce(function (a, b) { return a + b; }, 0); };
    var chk = function () { return vals.filter(function (v) { return v === true; }).length; };
    switch (op) {
      case 'count': return n;
      case 'checked': return chk();
      case 'pct_checked': return n ? Math.round(chk() / n * 100) : null;
      case 'sum': return nums.length ? r2(s()) : null;
      case 'avg': return nums.length ? r2(s() / nums.length) : null;
      case 'min': return nums.length ? r2(Math.min.apply(null, nums)) : null;
      case 'max': return nums.length ? r2(Math.max.apply(null, nums)) : null;
    }
    return null;
  }
  // Filterwert einer Zahlenspalte: Eingabe in der Sprache der Oberflaeche, gespeichert als "1200.5" (BUG-013)
  function numStore(x) { var n = HK.parseNum(x); return String(x).trim() === '' || isNaN(n) ? String(x).trim() : String(n); }
  var CALC_P = [['div', 'A ÷ B', '÷'], ['pct', T('A in % von B'), '%'], ['mul', 'A × B', '×'], ['add', 'A + B', '+'], ['sub', 'A − B', '−']];
  // "Berechnet": aus zwei Zahlen-Spalten der Zeile, immer frisch (wird nie gespeichert)
  function calcValue2(p, r) {
    var pv = r.props || {}, num = function (k) { var v = pv[k]; return v == null || v === '' || isNaN(Number(v)) ? null : Number(v); };
    var a = num(p.a), b = num(p.b), op = p.op || 'div', v;
    if (op === 'add' || op === 'sub') { if (a == null && b == null) return null; a = a || 0; b = b || 0; }
    else if (a == null || b == null) return null;
    if (op === 'div' || op === 'pct') { if (!b) return null; v = a / b * (op === 'pct' ? 100 : 1); }
    else v = op === 'mul' ? a * b : op === 'add' ? a + b : a - b;
    return Math.round(v * 10000) / 10000;
  }
  var fStamp = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  function stampText(ts) { return ts ? fStamp.format(new Date(ts * 1000)) : ''; }
  function isoDay(ts) { var d = new Date(ts * 1000); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  var fNum = new Intl.NumberFormat(window.SAGA_LOCALE, { maximumFractionDigits: 2 }), fEur = new Intl.NumberFormat(window.SAGA_LOCALE, { style: 'currency', currency: 'EUR' });
  var fInt = new Intl.NumberFormat(window.SAGA_LOCALE, { maximumFractionDigits: 0 });
  // Fix27 #10: Prozent immer ganzzahlig in der Schreibweise der Sprache ("41 %", en "41%"), Euro mit 2 Nachkommastellen
  var fPct = new Intl.NumberFormat(window.SAGA_LOCALE, { style: 'percent', maximumFractionDigits: 0 });
  function pctText(v) { return fPct.format((Number(v) || 0) / 100); }
  function numText(p, v) { return p.fmt === 'percent' ? pctText(v) : p.fmt === 'euro' ? fEur.format(v) : fNum.format(v); }
  function ring(pct) {
    var NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), C = 2 * Math.PI * 7.5;
    svg.setAttribute('viewBox', '0 0 20 20'); svg.setAttribute('class', 'nfmt-ring'); svg.setAttribute('aria-hidden', 'true');
    [['nfmt-track', C + ' 0'], ['nfmt-prog', (pct / 100 * C).toFixed(2) + ' ' + C]].forEach(function (x) {
      var c = document.createElementNS(NS, 'circle'); c.setAttribute('cx', '10'); c.setAttribute('cy', '10'); c.setAttribute('r', '7.5');
      c.setAttribute('class', x[0]); c.setAttribute('stroke-dasharray', x[1]); c.setAttribute('transform', 'rotate(-90 10 10)'); svg.appendChild(c);
    });
    return svg;
  }
  // Wert einer Formel/eines Rollups (fertig vom Server) bzw. "#Fehler" mit Erklaerung
  function fxText(p, v) {
    if (v == null || v === '') return '';
    if (Array.isArray(v)) return v.join(', ');
    if (v === true) return '✓';
    if (v === false) return '';
    if (p.rtype === 'date' && typeof v === 'string' && /^\d{4}-\d{2}-\d{2}/.test(v)) {
      var d = new Date(v.length > 10 ? v : v + 'T00:00:00');
      return isNaN(d) ? v : (v.length > 10 ? fStampFx.format(d) : fDate2.format(d));
    }
    if (typeof v === 'number') return numText(p, v);
    return String(v);
  }
  var fStampFx = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  var fHM = new Intl.DateTimeFormat(window.SAGA_LOCALE, { hour: '2-digit', minute: '2-digit' });
  // 2.5 (datetime1): Wert einer Datums-Eigenschaft lesbar - Tag, Zeitpunkt (Ortszeit des Betrachters) oder Zeitraum
  function dtDate(s) {                             // ein Teil -> {d: Date, time: bool} | null
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}/.test(s || '')) return null;
    var d = s.length > 10 ? new Date(s) : new Date(s + 'T00:00:00');
    return isNaN(d) ? null : { d: d, time: s.length > 10 };
  }
  function dateText(v) {
    if (typeof v !== 'string') return String(v);
    var ps = v.split('/'), a = dtDate(ps[0]), b = ps.length === 2 ? dtDate(ps[1]) : null;
    if (!a) return v;
    var fa = a.time ? fStampFx.format(a.d) : fDate2.format(a.d);
    if (!b) return fa;
    var same = ymd(a.d) === ymd(b.d);
    return fa + ' – ' + (b.time ? (same ? fHM.format(b.d) : fStampFx.format(b.d)) : fDate2.format(b.d));
  }
  function dateTitle(v) {                          // Originalzeit, wenn die Zone abweicht (Tooltip)
    if (typeof v !== 'string' || v.indexOf('T') < 0) return '';
    var m = /T([0-9]{2}:[0-9]{2})([+-][0-9]{2}:[0-9]{2})/.exec(v), d = dtDate(v.split('/')[0]);
    if (!m || !d) return '';
    var off = -d.d.getTimezoneOffset(), mine = (off < 0 ? '-' : '+') + String(Math.floor(Math.abs(off) / 60)).padStart(2, '0') + ':' + String(Math.abs(off) % 60).padStart(2, '0');
    return mine === m[2] ? '' : T('Eingetragen: {t} (UTC{off})', { t: v.slice(0, 10) + ' ' + m[1], off: m[2] });
  }
  function ymd(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }   // lokal, nicht UTC
  function localStamp(day, hm) {                   // 'JJJJ-MM-TT' + 'HH:MM' (Ortszeit) -> 'JJJJ-MM-TTTHH:MM+hh:mm'
    var d = new Date(+day.slice(0, 4), +day.slice(5, 7) - 1, +day.slice(8, 10), +hm.slice(0, 2), +hm.slice(3, 5));
    var off = -d.getTimezoneOffset(), sg = off < 0 ? '-' : '+'; off = Math.abs(off);
    return ymd(d) + 'T' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') + sg + String(Math.floor(off / 60)).padStart(2, '0') + ':' + String(off % 60).padStart(2, '0');
  }
  function fxNode(p, r) {
    var err = (r.fx_err || {})[p.id], v = (r.props || {})[p.id];
    if (err) { var e = el('span', 'fx-err', T('#Fehler')); e.title = FX_ERR[err] || T('Formel fehlerhaft'); return e; }
    if (v == null || v === '' || v === false || (Array.isArray(v) && !v.length)) return null;
    if (typeof v === 'number' && p.rtype === 'number') return numNode(p, v);
    if (v === true) return el('span', 'fx-val fx-check', '✓');
    return el('span', 'fx-val', fxText(p, v));
  }
  // Kopf einer Gruppe/Board-Spalte: Option als Marke, Formel-Wert als Text
  function groupChip(o, g) {
    if (!o.fx) return optChip(o);
    if (o.person) return personChips(o.person);
    var t = g.rtype === 'checkbox' ? (o.v === true ? '☑ ' + g.name : '☐ ' + g.name) : fxText(g, o.v);
    return el('span', 'opt opt-gray fx-group', t);
  }
  function numNode(p, v) {
    var s = el('span', 'nfmt'), pct = Math.max(0, Math.min(100, Number(v) || 0));
    s.appendChild(el('span', 'nfmt-t', numText(p, v)));
    if (p.show === 'ring') s.appendChild(ring(pct));
    if (p.show === 'bar') { var b = el('span', 'nfmt-bar'), f = el('span', 'nfmt-fill'); f.style.width = pct + '%'; b.appendChild(f); s.appendChild(b); }
    return s;
  }

  // Textfeld in einem Menue: schon beim Tippen speichern (verzoegert), sofort bei Enter und beim Verlassen.
  // 'change' allein reicht NICHT: Safari feuert es nicht, wenn das Menue beim Schliessen das Feld entfernt
  // (Chrome schon) - Umbenennungen gingen dort still verloren.
  function liveText(inp, apply, onEnter) {
    var t = null, last = inp.value;
    function go() { clearTimeout(t); if (inp.value === last) return; last = inp.value; apply(inp.value); }
    inp.addEventListener('input', function () { clearTimeout(t); t = setTimeout(go, 450); });
    inp.addEventListener('blur', go);
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); go(); if (onEnter) onEnter(); } });
  }

  // --- Lange Tabellen/Listen (2.2): nur der sichtbare Ausschnitt steht im DOM -------------------------------------------
  // Ab VLIST_MIN Eintraegen setzt vlist nur die Eintraege im Sichtfenster (+ Vorlauf VLIST_OVER px oben/unten) ein;
  // Platzhalter halten die volle Scrollhoehe. Gemessene Hoehen merkt sich die Ansicht je Eintrag (hcache), unbekannte
  // werden geschaetzt. Der Eintrag mit dem Fokus bleibt immer im DOM (laufende Eingaben gehen nicht verloren); Tab/Enter
  // laufen ueber den Vorlauf weiter. Drucken: vorher alle Eintraege einsetzen, danach wieder nur den Ausschnitt.
  // box: Eltern der Eintraege (tbody bzw. Liste), make(i) -> Knoten, key(i) -> Schluessel fuer hcache, pad(px) ->
  // Platzhalter, end: fester letzter Knoten in box (oder null), after(nodes): nach dem Einsetzen neuer Knoten.
  var VLIST_MIN = 150, VLIST_OVER = 900, BOARD_PAGE = 50;
  // 3156: Board - nur die ersten Spalten setzen ihre ersten Karten sofort ein (am Handy sind 1-2 Spalten sichtbar), alle
  // anderen Spalten fuellt chunked in 12-ms-Haeppchen nach (vorher 60 Karten je Spalte sofort: 300 Karten = ein Task von ~150 ms
  // ungedrosselt, ~600 ms bei 4x)
  var BOARD_SYNC_COLS = 2, BOARD_FIRST = 12;
  // Drucken: im Board alle Karten einsetzen (sonst nur die ersten je Spalte)
  // (3156: zuerst alle noch laufenden Haeppchen synchron beenden, dann "Mehr laden" bis zum Limit)
  window.addEventListener('beforeprint', function () {
    [].forEach.call(document.querySelectorAll('.board-cards'), function (l) { if (l.hkFlush) l.hkFlush(); });
    [].forEach.call(document.querySelectorAll('.board-more'), function (b) { if (b.hkAll) b.hkAll(); });
  });
  function vlist(box, n, make, key, pad, end, hcache, after) {
    var H = new Array(n), nodes = new Map(), pads = [], raf = 0, all = false, clips = null, pin = -1, est = hcache.est || 38;
    var idxOf = new Map(), rowRO = window.ResizeObserver ? new ResizeObserver(function (es) { rowsResized(es); }) : null;
    for (var i = 0; i < n; i++) H[i] = hcache.get(key(i)) || 0;
    function off() { var o = new Array(n + 1); o[0] = 0; for (var k = 0; k < n; k++) o[k + 1] = o[k] + (H[k] || est); return o; }
    function clipRange() {                       // sichtbarer Bereich (Fenster geschnitten mit scrollenden Vorfahren)
      var c0 = 0, c1 = window.innerHeight || document.documentElement.clientHeight;
      if (!clips) {
        clips = [];
        for (var x = box.parentElement; x && x !== document.body && x !== document.documentElement; x = x.parentElement) {
          var cs = getComputedStyle(x); if (cs.overflowY !== 'visible') clips.push(x);
        }
      }
      clips.forEach(function (x) { var r = x.getBoundingClientRect(); if (r.height) { c0 = Math.max(c0, r.top); c1 = Math.min(c1, r.bottom); } });
      return [c0, c1];
    }
    function focusedIdx() {
      var a = document.activeElement, hit = -1;
      if (!a || !box.contains(a)) return -1;
      nodes.forEach(function (nd, k) { if (nd.contains(a)) hit = k; });
      return hit;
    }
    function insert(k, prev) {
      var nd = make(k); nodes.set(k, nd);
      box.insertBefore(nd, prev ? prev.nextSibling : box.firstChild);
      if (rowRO) { idxOf.set(nd, k); rowRO.observe(nd); }
      return nd;
    }
    function drop(k, nd) { nd.remove(); nodes.delete(k); if (rowRO) { rowRO.unobserve(nd); idxOf.delete(nd); } }
    var seen = false, tries = 0;
    function update() {
      raf = 0;
      if (!box.isConnected) {                    // noch nicht eingehaengt (eingebettet): spaeter; schon entfernt: abmelden
        if (seen) detach(); else if (tries++ < 300) schedule();
        return;
      }
      seen = true;
      if (all) return;
      var o = off(), top = box.getBoundingClientRect().top, c = clipRange(), y0, y1;
      if (c[1] <= c[0]) { y0 = 0; y1 = 600; } else { y0 = c[0] - top - VLIST_OVER; y1 = c[1] - top + VLIST_OVER; }
      var a = 0; while (a < n - 1 && o[a + 1] <= y0) a++;
      var b = a; while (b < n - 1 && o[b + 1] < y1) b++;
      var want = {}, f = focusedIdx(), W = [];
      for (var k = a; k <= b && n; k++) want[k] = 1;
      if (f >= 0) want[f] = 1;
      if (pin >= 0 && pin < n) want[pin] = 1;
      pads.forEach(function (p) { p.remove(); }); pads = [];
      nodes.forEach(function (nd, k) { if (!want[k]) drop(k, nd); });
      Object.keys(want).forEach(function (k) { W.push(+k); }); W.sort(function (x, y) { return x - y; });
      var prev = null, fresh = [];
      W.forEach(function (k) { var nd = nodes.get(k); if (!nd) { nd = insert(k, prev); fresh.push(nd); } prev = nd; });
      if (fresh.length && after) after(fresh);
      // Bughunt P06: Hoehen misst der ResizeObserver der Zeilen (nach dem Layout dieses Frames, kein erzwungenes Layout
      // hier); nur ohne ResizeObserver wie frueher sofort per offsetHeight
      var changed = rowRO ? false : measure(W);
      place(W);
      if (changed) schedule();                   // geschaetzte Hoehen korrigiert: Ausschnitt noch einmal pruefen
    }
    // Neue/geaenderte Zeilenhoehen (ResizeObserver): laeuft nach dem Layout, offsetHeight kostet hier nichts. Weicht eine
    // Hoehe von der fuer die Platzhalter angenommenen ab, die Platzhalter gleich (noch vor dem Zeichnen) neu setzen und
    // den Ausschnitt im naechsten Frame pruefen - wie frueher nach measure().
    function rowsResized(es) {
      if (all) return;
      var changed = false, sum = 0, cnt = 0;
      es.forEach(function (e) {
        var nd = e.target, k = idxOf.get(nd);
        if (k == null || nodes.get(k) !== nd) return;
        var hh = nd.offsetHeight; if (!hh) return;
        sum += hh; cnt++;
        if (hh !== (H[k] || est)) changed = true;
        if (hh !== H[k]) { H[k] = hh; hcache.set(key(k), hh); }
      });
      if (cnt && !hcache.est) { est = hcache.est = Math.round(sum / cnt); changed = true; }
      if (!changed || !box.isConnected) return;
      pads.forEach(function (p) { p.remove(); }); pads = [];
      var W = []; nodes.forEach(function (nd, k) { W.push(k); }); W.sort(function (x, y) { return x - y; });
      place(W); schedule();
    }
    function measure(W) {
      var changed = false, sum = 0, cnt = 0;
      W.forEach(function (k) {
        var hh = nodes.get(k).offsetHeight; if (!hh) return;
        sum += hh; cnt++;
        if (hh !== H[k]) { H[k] = hh; hcache.set(key(k), hh); changed = true; }
      });
      if (cnt && !hcache.est) { est = hcache.est = Math.round(sum / cnt); changed = true; }
      return changed;
    }
    function place(W) {                          // Platzhalter vor, zwischen und nach den eingesetzten Eintraegen
      var o = off();
      function gap(px, ref) { if (px <= 0) return; var p = pad(px); box.insertBefore(p, ref); pads.push(p); }
      if (!W.length) { gap(o[n], end); return; }
      gap(o[W[0]], nodes.get(W[0]));
      for (var k = 0; k < W.length - 1; k++) if (W[k + 1] > W[k] + 1) gap(o[W[k + 1]] - o[W[k] + 1], nodes.get(W[k + 1]));
      gap(o[n] - o[W[W.length - 1] + 1], end);
    }
    function schedule() { if (!raf) raf = requestAnimationFrame(update); }
    function renderAll() {                       // Drucken: alles einsetzen
      all = true; pads.forEach(function (p) { p.remove(); }); pads = [];
      var prev = null, fresh = [];
      for (var k = 0; k < n; k++) { var nd = nodes.get(k); if (!nd) { nd = insert(k, prev); fresh.push(nd); } prev = nd; }
      if (fresh.length && after) after(fresh);
    }
    function afterPrint() { all = false; update(); }
    var ro = window.ResizeObserver ? new ResizeObserver(schedule) : null;     // sichtbar geworden, Spaltenbreite ...
    function detach() {
      document.removeEventListener('scroll', schedule, true); window.removeEventListener('resize', schedule);
      window.removeEventListener('beforeprint', renderAll); window.removeEventListener('afterprint', afterPrint);
      if (ro) ro.disconnect();
      if (rowRO) rowRO.disconnect();
    }
    document.addEventListener('scroll', schedule, { capture: true, passive: true }); window.addEventListener('resize', schedule);
    window.addEventListener('beforeprint', renderAll); window.addEventListener('afterprint', afterPrint);
    if (ro) ro.observe(box);
    return {
      update: update, schedule: schedule, renderAll: renderAll,
      node: function (k) { return nodes.get(k) || null; },
      reveal: function (k) {                     // Eintrag k einsetzen und ins Bild holen -> Knoten
        if (k < 0 || k >= n) return null;
        pin = k; update(); var nd = nodes.get(k);
        if (nd && nd.scrollIntoView) nd.scrollIntoView({ block: 'nearest' });
        update(); pin = -1; return nodes.get(k) || null;
      }
    };
  }

  // --- Datenbank-Ansicht als Baustein: jede Instanz hat ihren EIGENEN Zustand (Seite, eingebettet, Zeilen-Eigenschaften)
  function makeDbView(BOX, OPTS) {
    OPTS = OPTS || {};
    var DB = { id: null, schema: { props: [] }, rows: [], role: 'owner' };
    function locked() { return !!DB.schema.locked; }
    // Freigabe nur Lesen/Kommentieren: Werte nur anzeigen, keine neuen Eintraege/Spalten; Ansichten (Sortierung, Filter)
    // lassen sich ausprobieren, werden aber nicht gespeichert
    function ro() { return DB.role === 'view' || DB.role === 'comment' || (!OPTS.embedded && !BOX && roRole()); }
    // Eingebettete Datenbank (wie Notions "Linked View"): EIGENE Ansichten im Block, Spalten bleiben gemeinsam
    function views() { return DB.localViews || DB.schema.views; }
    function viewsLocked() { return locked() && !DB.localViews; }   // Sperre schuetzt Datenbank-Ansichten, nicht die eines Blocks
    function cleanViews(vs) {                      // Verweise auf geloeschte Spalten entfernen (der Server bereinigt Block-Ansichten nicht)
      var ok = function (pid) { return pid === 'title' || !!propById(pid); };
      (vs || []).forEach(function (v) {
        ['filters', 'colors', 'sorts'].forEach(function (k) { if (v[k]) { v[k] = v[k].filter(function (f) { return f && ok(f.pid); }); if (!v[k].length) delete v[k]; } });
        ['hidden', 'order'].forEach(function (k) { if (v[k]) { v[k] = v[k].filter(ok); if (!v[k].length) delete v[k]; } });
        if (v.widths) Object.keys(v.widths).forEach(function (k) { if (!ok(k)) delete v.widths[k]; });
        ['group', 'group_by', 'date_by', 'end_by', 'deps'].forEach(function (k) { if (v[k] && !ok(v[k])) delete v[k]; });
      });
      return vs;
    }
    function initLocalViews() {
      var stored = OPTS.getViews && OPTS.getViews();
      if (stored && stored.length) return cleanViews(JSON.parse(JSON.stringify(stored)));
      // Erste Einbettung / alte Einbettung: nur die Ansicht uebernehmen, die der Block gerade zeigt
      var cur = OPTS.getView && OPTS.getView(), base = DB.schema.views.find(function (v) { return v.id === cur; }) || DB.schema.views[0];
      var nv = JSON.parse(JSON.stringify(base));
      // 2686: frisch eingebettete Datenbank (Marke fresh, nur beim Einbetten gesetzt): Tabelle/Liste/Galerie mit 10 Eintraegen pro Seite.
      // Alte Einbettungen ohne Ansichten im Block und die Datenbank selbst bleiben unveraendert.
      if (OPTS.isFresh && OPTS.isFresh() && (nv.type === 'table' || nv.type === 'list' || nv.type === 'gallery') && !nv.page_size) nv.page_size = 10;
      return [nv];
    }
    function lockedHint() { HK.toast(T('🔒 Die Datenbank ist gesperrt – unter „⚙ Ansicht“ entsperren.')); }
    function setLocked(on) { DB.schema.locked = on || undefined; if (!on) delete DB.schema.locked; saveSchema().then(renderDb); HK.toast(on ? T('🔒 Datenbank gesperrt') : T('🔓 Datenbank entsperrt')); }
    function rowColor(r) {                         // bedingte Farbe: erste passende Regel der Ansicht
      var cr = curView().colors || [];
      for (var i = 0; i < cr.length; i++) { try { if (matchFilter(r, cr[i])) return cr[i].color; } catch (e) { /* unvollstaendige Regel */ } }
      return null;
    }
    function tint(node, r) { var c = rowColor(r); if (c) node.classList.add('rc', 'rc-' + c); return node; }
    function setViewId(id) { if (OPTS.setView) OPTS.setView(id); else HK.store('hk-db-view-' + DB.id, id); }
    function propById(pid) { return DB.schema.props.find(function (p) { return p.id === pid; }); }

    function saveSchema() {
      if (ro()) return Promise.resolve();                                        // nur Lesen: nichts speichern
      if (DB.localViews && OPTS.saveViews) OPTS.saveViews(DB.localViews);        // Block-Ansichten -> Seiteninhalt
      var snap = JSON.stringify(DB.schema);
      if (snap === DB.snap) return Promise.resolve();                            // Datenbank selbst unveraendert
      // srev: Stand des Schemas - der Server loescht so keine Spalten, die inzwischen jemand anderes angelegt hat (BUG-001)
      return api('PATCH', '/api/notes/' + DB.id, { schema: DB.schema }).then(function (d) {
        // srev in den GESENDETEN Stand uebernehmen - nicht den aktuellen Stand neu einlesen: was waehrend der Anfrage
        // geaendert wurde (z. B. Diagramm-Darstellung gleich nach der Rechenart), gilt sonst als gespeichert und geht verloren
        if (d && d.srev != null) { DB.schema.srev = d.srev; var sent = JSON.parse(snap); sent.srev = d.srev; snap = JSON.stringify(sent); }
        DB.snap = snap; return d;
      })
        .catch(function (err) { HK.toast(T('Spalte nicht gespeichert: {err}', { err: err.message })); throw err; });
    }
    function setProp(row, pid, value) {
      if (ro()) return Promise.resolve();
      var patch = {}; patch[pid] = value;
      return api('PATCH', '/api/notes/' + row.id, { props: patch }).then(function (d) {
        wgSoon();                              // fix27 #3: Kennzahlen der Seite nach eigener Aenderung neu
        if (value === null || value === '' || value === false || (Array.isArray(value) && !value.length)) delete row.props[pid]; else row.props[pid] = value;
        if (d && d.values && typeof d.values === 'object') {          // 2.5: Personen/Dateien so, wie der Server sie gespeichert hat
          addPeople(d.people);
          Object.keys(d.values).forEach(function (k) { var x = d.values[k]; if (x == null || (Array.isArray(x) && !x.length)) delete row.props[k]; else row.props[k] = x; });
        }
        applyCalc(row, d);
      }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
    }

    // 2.5: PATCH-Antwort traegt die neu gerechneten Formel-/Rollup-Werte der Zeile (calc, fx_err) - sofort anzeigen
    function applyCalc(row, d) {
      if (!d || !d.calc || typeof d.calc !== 'object') return;
      Object.keys(d.calc).forEach(function (k) { var x = d.calc[k]; if (x == null) delete row.props[k]; else row.props[k] = x; });
      row.fx_err = d.fx_err && Object.keys(d.fx_err).length ? d.fx_err : undefined;
      if (DB.schema.props.some(isFx)) setTimeout(function () { refreshRow(row); }, 0);
      rowDepSoon();
    }
    // Ticket 2373/2751: Formeln mit prev()/next()/cumsum() (p.rowdep vom Server) - eine Aenderung kann Werte ANDERER Zeilen aendern
    // (Nachbarn, Reihenfolge): Ansichten dieser Datenbank gebuendelt neu laden (wartet, solange eine Zelle bearbeitet wird)
    function rowDepSoon() {
      if (DB.id > 0 && (DB.schema.props || []).some(function (p) { return p.type === 'formula' && p.rowdep; })) dbLiveReload(DB.id);
    }
    function refreshRow(row) {                     // Zellen der Formeln/Rollups dieser Zeile neu zeichnen
      if (!BOX) return;
      var tr = BOX.querySelector('tr[data-id="' + row.id + '"]'); if (!tr) return;
      var vis = visibleProps(), cells = tr.querySelectorAll('td.db-cell:not(.db-title):not(.db-cell-pad)');
      vis.forEach(function (p, i) { if (isFx(p) && cells[i]) refreshCell(cells[i], p, row); });
    }
    // 2.5: Personen auswaehlen - nur, wer Zugriff auf die Datenbank hat (GET /api/notes/{db}/people, Suche nach Name)
    function personMenu(anchor, prop, row, onDone) {
      HK.openMenu(anchor, function (m) {
        var cur = (row.props[prop.id] || []).slice(), single = prop.multi === false, t0 = null;
        var inp = el('input', 'menu-input'); inp.type = 'text'; inp.maxLength = 60; inp.placeholder = T('Person suchen …'); inp.setAttribute('aria-label', T('Person suchen …'));
        m.appendChild(inp);
        var list = el('div', 'menu-opts'); m.appendChild(list);
        function toggle(ref) {
          var a = single ? (cur[0] === ref ? [] : [ref]) : cur.slice(), i = a.indexOf(ref);
          if (!single) { if (i >= 0) a.splice(i, 1); else a.push(ref); }
          HK.closeMenu(); setProp(row, prop.id, a.length ? a : null).then(onDone);
        }
        function item(p) {
          var b = el('button', 'menu-item opt-item'); b.type = 'button'; b.appendChild(personChips([p.ref]));
          if (p.me) b.appendChild(el('span', 'mi-hint', T('ich')));
          if (cur.indexOf(p.ref) >= 0) b.appendChild(el('span', 'opt-check', '✓'));
          b.addEventListener('click', function () { toggle(p.ref); }); return b;
        }
        function draw(people) {
          list.textContent = '';
          cur.filter(function (r) { return !people.some(function (p) { return p.ref === r; }); }).forEach(function (r) {
            list.appendChild(item({ ref: r }));                 // eingetragen, aber (nicht mehr) in der Auswahl: abwaehlbar
          });
          people.forEach(function (p) { PEOPLE[p.ref] = PEOPLE[p.ref] || { name: p.name, avatar: p.avatar, me: p.me, remote: p.remote }; list.appendChild(item(p)); });
          if (!list.childNodes.length) list.appendChild(el('div', 'menu-hint', T('Keine Person mit Zugriff gefunden.')));
        }
        function load() {
          api('GET', '/api/notes/' + DB.id + '/people?q=' + encodeURIComponent(inp.value.trim())).then(function (d) { draw(d.people || []); })
            .catch(function (err) { list.textContent = ''; list.appendChild(el('div', 'menu-hint', err.message)); });
        }
        inp.addEventListener('input', function () { clearTimeout(t0); t0 = setTimeout(load, 200); });
        inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); var f = list.querySelector('.menu-item'); if (f) f.click(); } });
        load(); setTimeout(function () { inp.focus(); }, 0);
      });
    }
    // 2.5: Dateien einer Zeile: Liste (oeffnen, entfernen) und Hochladen (gehoert dem Eigentuemer der Datenbank)
    function filesMenu(anchor, prop, row, onDone) {
      HK.openMenu(anchor, function (m) {
        var cur = (row.props[prop.id] || []).slice(), max = prop.max || 10;
        m.appendChild(HK.menuLabel(prop.name));
        cur.forEach(function (f, i) {
          var line = el('div', 'fl-line'); line.appendChild(fileChips([f], true));
          if (f.size) line.appendChild(el('span', 'mi-hint', fileSize(f.size)));
          var x = el('button', 'flt-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Datei entfernen'));
          x.addEventListener('click', function () { var a = cur.slice(); a.splice(i, 1); HK.closeMenu(); setProp(row, prop.id, a.length ? a : null).then(onDone); });
          line.appendChild(x); m.appendChild(line);
        });
        if (cur.length < max) {
          var fi = el('input'); fi.type = 'file'; fi.hidden = true; fi.multiple = true;
          var up = el('button', 'menu-item', T('+ Datei hochladen …')); up.type = 'button';
          up.addEventListener('click', function () { fi.click(); });
          fi.addEventListener('change', function () {
            var fs = Array.prototype.slice.call(fi.files || [], 0, max - cur.length); if (!fs.length) return;
            up.disabled = true; up.textContent = T('Hochladen …');
            var done = [];
            fs.reduce(function (pr, f) {
              return pr.then(function () {
                var fd = new FormData(); fd.append('file', f, f.name);
                return fetch('/api/files?note=' + encodeURIComponent(row.id), { method: 'POST', credentials: 'same-origin', headers: { 'X-Saga': '1' }, body: fd })
                  .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || !d.file) throw new Error(d.error || ('HTTP ' + r.status)); done.push({ url: d.file.url, name: d.file.name }); }); });
              });
            }, Promise.resolve()).then(function () {
              HK.closeMenu(); return setProp(row, prop.id, cur.map(function (x) { return { url: x.url, name: x.name }; }).concat(done));
            }).then(onDone).catch(function (err) { HK.toast(T('Nicht hochgeladen: {err}', { err: err.message })); HK.closeMenu(); if (done.length) setProp(row, prop.id, cur.concat(done)).then(onDone); });
          });
          m.appendChild(up); m.appendChild(fi);
        } else m.appendChild(el('div', 'menu-hint', T('Höchstens {n} Dateien', { n: max })));
      });
    }
    // Auswahl-Menue fuer select / multi_select, inkl. neue Option anlegen
    // Relation bearbeiten: Eintraege der Ziel-Datenbank suchen, (ab)waehlen oder neu anlegen
    function relMenu(anchor, prop, row, onDone) {
      HK.openMenu(anchor, function (m) {
        var cur = (row.props[prop.id] || []).slice(), target = byId(prop.target);
        var inp = el('input', 'menu-input'); inp.type = 'text'; inp.maxLength = 200; inp.placeholder = T('Eintrag in „{db}“ suchen …', { db: label(target || {}) });
        m.appendChild(inp);
        var list = el('div', 'menu-opts'); m.appendChild(list);
        function toggle(id) {
          var a = cur.slice(), i = a.indexOf(id); if (i >= 0) a.splice(i, 1); else a.push(id);
          HK.closeMenu(); setProp(row, prop.id, a).then(onDone);
        }
        function draw() {
          list.textContent = ''; var q = inp.value.trim().toLowerCase();
          relRows(prop.target).filter(function (p) { return !q || label(p).toLowerCase().indexOf(q) >= 0; }).slice(0, 60).forEach(function (p) {
            var b = el('button', 'menu-item opt-item'); b.type = 'button';
            var l = el('span', 'mi-t'); if (p.icon) l.appendChild(icoNode(p.icon, '', 'rel-ic')); l.appendChild(document.createTextNode(label(p)));
            b.appendChild(l); if (cur.indexOf(p.id) >= 0) b.appendChild(el('span', 'opt-check', '✓'));
            b.addEventListener('click', function () { toggle(p.id); }); list.appendChild(b);
          });
          if (q) {
            var nb = el('button', 'menu-item'); nb.type = 'button'; nb.appendChild(el('span', 'mi-t', T('+ Neu in „{db}“: {name}', { db: label(target || {}), name: inp.value.trim() })));
            nb.addEventListener('click', function () {
              var name = inp.value.trim();
              // fix27 #7: Standardvorlage der Ziel-Datenbank nutzen (wie "+ Neu"), sonst leerer Eintrag
              api('GET', '/api/notes/' + prop.target + '/rows?limit=1').catch(function () { return {}; }).then(function (r) {
                var dt = r && r.schema && r.schema.default_tpl;
                if (dt && (r.templates || []).some(function (t) { return t.id === dt; })) return api('POST', '/api/notes/' + dt + '/duplicate', { parent_id: prop.target, title: name });
                return api('POST', '/api/notes', { parent_id: prop.target, title: name });
              })
                .then(function (d) {
                  var listed = addRowLocal(prop.target, d, inp.value.trim()) ? Promise.resolve() : loadList();   // wie newRow
                  return listed.then(function () { cur.push(d.id); HK.closeMenu(); return setProp(row, prop.id, cur); });
                })
                .then(onDone).catch(function (err) { HK.toast(T('Nicht angelegt: {err}', { err: err.message })); });
            });
            list.appendChild(nb);
          }
          if (!list.childNodes.length) list.appendChild(el('div', 'menu-hint', target ? T('Noch keine Einträge – Namen eintippen.') : T('Ziel-Datenbank fehlt.')));
        }
        inp.addEventListener('input', draw);
        inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); var f = list.querySelector('.menu-item'); if (f) f.click(); } });
        draw(); setTimeout(function () { inp.focus(); }, 0);
      });
    }
    function optionMenu(anchor, prop, row, onDone) {
      HK.openMenu(anchor, function (m) {
        var multi = prop.type === 'multi_select', cur = row.props[prop.id];
        var inp = el('input', 'menu-input'); inp.type = 'text'; inp.maxLength = 40; inp.placeholder = T('Option suchen oder anlegen …');
        m.appendChild(inp);
        var list = el('div', 'menu-opts'); m.appendChild(list);
        function choose(o) {
          var v = multi ? (function () { var a = (cur || []).slice(), i = a.indexOf(o.id); if (i >= 0) a.splice(i, 1); else a.push(o.id); return a; })()
                        : (cur === o.id ? null : o.id);
          HK.closeMenu(); setProp(row, prop.id, v).then(onDone);
        }
        function draw() {
          list.textContent = ''; var q = inp.value.trim().toLowerCase(), any = false;
          (prop.options || []).forEach(function (o) {
            if (q && o.name.toLowerCase().indexOf(q) < 0) return; any = true;
            var b = el('button', 'menu-item opt-item'); b.type = 'button'; b.appendChild(optChip(o));
            var on = multi ? (cur || []).indexOf(o.id) >= 0 : cur === o.id;
            if (on) b.appendChild(el('span', 'opt-check', '✓'));
            b.addEventListener('click', function () { choose(o); }); list.appendChild(b);
          });
          if (q && !(prop.options || []).some(function (o) { return o.name.toLowerCase() === q; })) {
            var nb = el('button', 'menu-item'); nb.type = 'button'; nb.appendChild(document.createTextNode(T('+ Anlegen:') + ' '));
            nb.appendChild(optChip({ name: inp.value.trim(), color: COLORS[(prop.options || []).length % COLORS.length] }));
            if (!locked()) { nb.addEventListener('click', create); list.appendChild(nb); }
          } else if (!any) list.appendChild(el('div', 'menu-hint', T('Noch keine Optionen – Namen eintippen.')));
        }
        function create() {
          if (locked()) { lockedHint(); return; }
          var o = { id: rid(), name: inp.value.trim().slice(0, 40), color: COLORS[(prop.options || []).length % COLORS.length] };
          prop.options = (prop.options || []).concat([o]);
          saveSchema().then(function () { choose(o); });
        }
        inp.addEventListener('input', draw);
        inp.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); var first = list.querySelector('.menu-item'); if (first) first.click(); }
        });
        draw(); setTimeout(function () { inp.focus(); }, 0);
      });
    }

    // 2.5 (datetime1): Datum mit Uhrzeit und/oder Zeitraum bearbeiten (Ortszeit -> Wert mit Offset)
    function dateMenu(anchor, prop, row, onDone) {
      HK.openMenu(anchor, function (m) {
        var v = row.props[prop.id] || '', ps = typeof v === 'string' ? v.split('/') : [], box = el('div', 'dt-box');
        function part(s) { var d = dtDate(s || ''); return d ? { day: ymd(d.d), hm: d.time ? String(d.d.getHours()).padStart(2, '0') + ':' + String(d.d.getMinutes()).padStart(2, '0') : '' } : { day: '', hm: '' }; }
        var a = part(ps[0]), b = part(ps[1]), withTime = !!(prop.time || a.hm), withEnd = !!(prop.range || ps.length === 2);
        function inputs(lbl, p0) {
          var line = el('div', 'dt-line'); line.appendChild(el('span', 'dt-lbl', lbl));
          var di = el('input', 'flt-val'); di.type = 'date'; di.value = p0.day; di.setAttribute('aria-label', lbl);
          var hi = el('input', 'flt-val dt-time'); hi.type = 'time'; hi.value = p0.hm; hi.hidden = !withTime; hi.setAttribute('aria-label', lbl + ' ' + T('Uhrzeit'));
          line.appendChild(di); line.appendChild(hi); box.appendChild(line); return [di, hi];
        }
        var A = inputs(T('Beginn'), a), B = inputs(T('Ende'), b);
        B[0].parentNode.hidden = !withEnd;
        var tl = el('label', 'vs-row vs-check'), tc = el('input'); tc.type = 'checkbox'; tc.checked = withTime;
        tc.addEventListener('change', function () { withTime = tc.checked; A[1].hidden = B[1].hidden = !withTime; if (withTime && !A[1].value) A[1].value = '09:00'; });
        tl.appendChild(tc); tl.appendChild(el('span', 'vs-lbl', T('Mit Uhrzeit'))); box.appendChild(tl);
        var el2 = el('label', 'vs-row vs-check'), ec = el('input'); ec.type = 'checkbox'; ec.checked = withEnd;
        ec.addEventListener('change', function () { withEnd = ec.checked; B[0].parentNode.hidden = !withEnd; if (withEnd && !B[0].value) B[0].value = A[0].value; });
        el2.appendChild(ec); el2.appendChild(el('span', 'vs-lbl', T('Enddatum'))); box.appendChild(el2);
        var foot = el('div', 'dt-foot'), sv = el('button', 'btn btn-primary', T('Übernehmen')), clr = el('button', 'btn', T('Leeren')); sv.type = clr.type = 'button';
        function val(P) { if (!P[0].value) return ''; return withTime && P[1].value ? localStamp(P[0].value, P[1].value) : P[0].value; }
        sv.addEventListener('click', function () {
          var x = val(A), y = withEnd ? val(B) : '';
          if (x && y && y !== x) x = x + '/' + y;
          // Uhrzeit/Ende bewusst entfernt: reiner Tag wuerde der Server wie bei alten Apps durch den alten Wert ersetzen -
          // "Tag/Tag" normalisiert er zu "Tag" (docs/APP-API.md)
          else if (x && x.length === 10 && typeof v === 'string' && v.length > 10) x = x + '/' + x;
          HK.closeMenu(); setProp(row, prop.id, x || null).then(onDone);
        });
        clr.addEventListener('click', function () { HK.closeMenu(); setProp(row, prop.id, null).then(onDone); });
        foot.appendChild(clr); foot.appendChild(sv); box.appendChild(foot);
        m.appendChild(box); setTimeout(function () { A[0].focus(); }, 0);
      });
    }

    // Editor-Element fuer einen Wert (Tabellenzelle und Eigenschaften-Bereich einer Zeile)
    // multi (2691): Eigenschaften-Ansicht eines Eintrags - Text bricht um (Textfeld waechst mit), die Tabelle bleibt einzeilig
    function valueEditor(prop, row, onDone, multi) {
      var v = propValue(prop, row), t = prop.type, wrap = el('div', 'val val-' + t);
      if (ro()) { var dv = valueDisplay(prop, row); wrap.classList.add('val-ro'); wrap.appendChild(dv || el('span', 'val-empty', '–')); return wrap; }
      if (AUTO[t]) { wrap.appendChild(el('span', 'val-auto', stampText(v))); return wrap; }      // automatisch, nur lesbar
      if (t === 'calc') { wrap.appendChild(v == null ? el('span', 'val-empty', '–') : numNode(prop, v)); wrap.title = T('Berechnet – Einstellung im Spaltenkopf'); return wrap; }
      if (isFx(prop)) { wrap.appendChild(fxNode(prop, row) || el('span', 'val-empty', '–')); if (!wrap.title) wrap.title = t === 'formula' ? T('Formel – bearbeiten im Spaltenkopf') : T('Rollup – Einstellung im Spaltenkopf'); return wrap; }
      // A11Y-19: der zugaengliche Name nennt Spalte UND Wert ("Status: In Arbeit") - vorher ueberschrieb "Status" den Wert
      function valName(btn, name) { var tx = (btn.textContent || '').replace(/\s+/g, ' ').trim(); btn.setAttribute('aria-label', name + ': ' + (tx || T('Leer'))); }
      if (t === 'checkbox') {
        var cb = el('input'); cb.type = 'checkbox'; cb.checked = !!v; cb.setAttribute('aria-label', prop.name);
        cb.addEventListener('change', function () { setProp(row, prop.id, cb.checked).then(onDone); });
        wrap.appendChild(cb); return wrap;
      }
      if (t === 'person' || t === 'files') {
        var pb = el('button', 'val-btn'); pb.type = 'button'; pb.setAttribute('aria-label', prop.name);
        if ((v || []).length) pb.appendChild(t === 'person' ? personChips(v) : fileChips(v, false)); else pb.appendChild(el('span', 'val-empty', T('Leer')));
        if ((DB.unsupported || []).indexOf(t) >= 0) { pb.disabled = true; pb.title = T('Auf dem Server dieser Datenbank nicht verfügbar'); }
        pb.addEventListener('click', function () { (t === 'person' ? personMenu : filesMenu)(pb, prop, row, onDone); });
        valName(pb, prop.name); wrap.appendChild(pb); return wrap;
      }
      if (t === 'relation') {
        var rb = el('button', 'val-btn'); rb.type = 'button'; rb.setAttribute('aria-label', prop.name);
        if ((v || []).some(function (id) { return byId(id); })) rb.appendChild(relChips(v, false)); else rb.appendChild(el('span', 'val-empty', T('Leer')));
        rb.addEventListener('click', function () { relMenu(rb, prop, row, onDone); });
        valName(rb, prop.name); wrap.appendChild(rb); return wrap;
      }
      if (t === 'select' || t === 'multi_select') {
        var b = el('button', 'val-btn'); b.type = 'button'; b.setAttribute('aria-label', prop.name);
        var ids = t === 'select' ? (v ? [v] : []) : (v || []);
        ids.forEach(function (id) { var o = (prop.options || []).find(function (x) { return x.id === id; }); if (o) b.appendChild(optChip(o)); });
        if (!ids.length) b.appendChild(el('span', 'val-empty', T('Leer')));
        b.addEventListener('click', function () { optionMenu(b, prop, row, onDone); });
        valName(b, prop.name); wrap.appendChild(b); return wrap;
      }
      if (t === 'number' && v != null && (prop.fmt || prop.show)) {        // formatierte Anzeige, Klick = bearbeiten
        var nb = el('button', 'val-btn val-numbtn'); nb.type = 'button'; nb.setAttribute('aria-label', T('{name} bearbeiten', { name: prop.name }));
        nb.appendChild(numNode(prop, v));
        nb.addEventListener('click', function () { wrap.textContent = ''; buildInput(); var i = wrap.querySelector('input'); if (i) { i.focus(); i.select(); } });
        valName(nb, prop.name); wrap.appendChild(nb); return wrap;
      }
      // Datum in der Sprache der Oberflaeche anzeigen (Nr. 150: <input type=date> zeigt das Format des Browsers, z. B.
      // mm/dd/yyyy in einer deutschen Oberflaeche); Klick = bearbeiten wie bei Zahlen
      if (t === 'date' && (prop.time || prop.range || (typeof v === 'string' && v.length > 10))) {     // 2.5: Uhrzeit/Zeitraum
        var dtb = el('button', 'val-btn val-datebtn'); dtb.type = 'button'; dtb.setAttribute('aria-label', T('{name} bearbeiten', { name: prop.name }));
        if (v) { dtb.textContent = dateText(v); dtb.title = dateTitle(v); } else dtb.appendChild(el('span', 'val-empty', T('Leer')));
        dtb.addEventListener('click', function () { dateMenu(dtb, prop, row, onDone); });
        valName(dtb, prop.name); wrap.appendChild(dtb); return wrap;
      }
      if (t === 'date' && typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v)) {
        var dbt = el('button', 'val-btn val-datebtn', fDate2.format(new Date(v + 'T00:00:00'))); dbt.type = 'button';
        dbt.setAttribute('aria-label', T('{name} bearbeiten', { name: prop.name }));
        dbt.addEventListener('click', function () {
          wrap.textContent = ''; buildInput(); var i = wrap.querySelector('input');
          if (i) { i.focus(); try { if (i.showPicker) i.showPicker(); } catch (e) { /* aeltere Browser */ } }
        });
        valName(dbt, prop.name); wrap.appendChild(dbt); return wrap;
      }
      // 2691 (Pruefer): mehrzeiliger Text in einer Zelle - <input> verlöre die Umbrueche still; bearbeitet wird im Eintrag
      if (t === 'text' && !multi && typeof v === 'string' && v.indexOf('\n') >= 0) {
        var mb = el('button', 'val-btn val-mlbtn', v.replace(/\s*\n\s*/g, ' ↵ ')); mb.type = 'button';
        mb.title = T('Mehrzeiliger Text – im Eintrag bearbeiten');
        mb.addEventListener('click', function () { openRowUI(row.id); });
        valName(mb, prop.name); wrap.appendChild(mb); return wrap;
      }
      buildInput(); return wrap;
      function buildInput() {
      var ta = multi && t === 'text';
      var inp = el(ta ? 'textarea' : 'input', ta ? 'val-in val-ta' : 'val-in'); inp.setAttribute('aria-label', prop.name);
      // Zahl als Text in der Sprache der Oberflaeche ("1.200,5" de): type=number las "1.200" als 1,2 (BUG-013)
      if (ta) { inp.rows = 1; inp.addEventListener('input', function () { growTitle(inp); }); requestAnimationFrame(function () { growTitle(inp); }); }
      else inp.type = t === 'date' ? 'date' : t === 'url' ? 'url' : 'text';
      if (t === 'number') inp.inputMode = 'decimal';
      inp.value = v == null ? '' : t === 'number' ? HK.editNum(v) : String(v); inp.placeholder = t === 'url' ? 'https://…' : '';
      function markEmpty() { inp.classList.toggle('is-empty', !inp.value); }
      markEmpty(); inp.addEventListener('input', markEmpty);
      var start = inp.value;
      function commit() {
        if (inp.value === start) { if (start !== '' && (t === 'date' || (t === 'number' && (prop.fmt || prop.show)))) onDone(); return; }   // zurueck zur Anzeige
        var nv = inp.value.trim(), num = t === 'number' && nv !== '' ? HK.parseNum(nv) : null;
        if (t === 'number' && nv !== '' && isNaN(num)) {                     // keine Zahl: Hinweis, alten Wert zeigen
          HK.toast(T('„{v}“ ist keine Zahl', { v: nv })); inp.value = start; markEmpty(); return;
        }
        start = inp.value;
        setProp(row, prop.id, nv === '' ? null : (t === 'number' ? num : nv)).then(onDone);
      }
      inp.addEventListener('change', commit); inp.addEventListener('blur', commit);
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !(ta && e.shiftKey)) { e.preventDefault(); inp.blur(); } if (e.key === 'Escape') { inp.value = start; inp.blur(); } });
      wrap.appendChild(inp);
      if (t === 'url' && v) {
        var a = el('a', 'val-link', '↗'); a.href = v; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = T('Öffnen');
        wrap.appendChild(a);
      }
      }
    }

    function sortKey(p, r) {
      if (!p) return (r.title || '').toLowerCase();
      var v = propValue(p, r);
      if (p.type === 'select') { var o = (p.options || []).findIndex(function (x) { return x.id === v; }); return o < 0 ? 1e9 : o; }
      if (p.type === 'person') return Array.isArray(v) && v.length ? personName(v[0]).toLowerCase() : null;   // wie saga/dbquery.py
      if (p.type === 'multi_select' || p.type === 'relation' || p.type === 'files' || (isFx(p) && p.rtype === 'list')) return (v || []).length;
      if (p.type === 'checkbox') return v ? 1 : 0;
      if (v == null) return null;
      if (p.type === 'date') { var dp = dateParts(v); if (dp) return dp[2]; }       // Uhrzeit/Zeitraum: Start in Ortszeit
      return typeof v === 'string' ? v.toLowerCase() : v;
    }
    function sortedRows() {                       // bis zu 3 Sortierstufen, Leeres immer nach unten
      var rows = filterRows(DB.rows), keys = (curView().sorts || []).map(function (s) {
        return { p: s.pid === 'title' ? null : propById(s.pid), d: s.dir === 'desc' ? -1 : 1 };
      }).filter(function (k) { return k.p !== undefined; });
      if (!keys.length) return rows;
      rows.sort(function (a, b) {
        for (var i = 0; i < keys.length; i++) {
          var x = sortKey(keys[i].p, a), y = sortKey(keys[i].p, b);
          if (x === y) continue; if (x == null) return 1; if (y == null) return -1;
          return (x < y ? -1 : 1) * keys[i].d;
        }
        return 0;
      });
      return rows;
    }
    function orderedProps(v) {                    // Reihenfolge pro Ansicht (view.order), Rest in Schema-Reihenfolge
      var o = (v || curView()).order || [];
      return DB.schema.props.slice().sort(function (a, b) {
        var x = o.indexOf(a.id), y = o.indexOf(b.id);
        return (x < 0 ? 1e6 + DB.schema.props.indexOf(a) : x) - (y < 0 ? 1e6 + DB.schema.props.indexOf(b) : y);
      });
    }
    function visibleProps() { var h = curView().hidden || []; return orderedProps().filter(function (p) { return h.indexOf(p.id) < 0; }); }
    // Gruppierung (Tabelle/Liste) nach einer Auswahl-Eigenschaft
    // 2.5: Unteraufgaben verschachtelt (view.sub) - wie saga/dbquery.py nest(): Kinder hinter den Eltern, Eltern-Kette
    // passender Kinder bleibt sichtbar, Kreise/fehlende Eltern -> oberste Ebene. Setzt r._depth, r._sub, r._kids.
    function nestRows(shown) {
      var sub = curView().sub; if (!sub || !sub.parent) return shown;
      var pid = sub.parent, byIdR = {}, keep = {}, order = {}, D = 10;
      DB.rows.forEach(function (r) { byIdR[r.id] = r; });
      function parentOf(r) { var v = (r.props || {})[pid]; return Array.isArray(v) && v.length && byIdR[v[0]] && v[0] !== r.id ? v[0] : null; }
      if (sub.mode === 'parents_only') return shown.filter(function (r) { r._depth = 0; return parentOf(r) === null; });
      shown.forEach(function (r, i) { order[r.id] = i; keep[r.id] = r; });
      shown.forEach(function (r) { for (var cur = parentOf(r), n = 0; cur !== null && n < D; n++) { keep[cur] = byIdR[cur]; cur = parentOf(byIdR[cur]); } });
      var rank = {}, k = 0; DB.rows.forEach(function (r) { rank[r.id] = r.id in order ? order[r.id] : shown.length + k++; });
      var kids = {}, roots = [];
      Object.keys(keep).forEach(function (id) {
        var r = keep[id], par = parentOf(r), seen = {}, cur = par, n = 0; seen[r.id] = 1;
        while (cur !== null && !seen[cur] && n++ < D) { seen[cur] = 1; cur = keep[cur] ? parentOf(byIdR[cur]) : null; }
        if (par === null || !keep[par] || cur !== null) roots.push(r.id); else (kids[par] = kids[par] || []).push(r.id);
      });
      var out = [], byRank = function (a, b) { return rank[a] - rank[b]; }, closed = DB.subClosed || (DB.subClosed = {});
      (function walk(ids, depth, hidden) {
        ids.sort(byRank).forEach(function (id) {
          var r = keep[id]; r._depth = depth; r._kids = (kids[id] || []).length; r._match = id in order;
          if (!hidden) out.push(r);
          walk(kids[id] || [], depth + 1, hidden || !!closed[id]);
        });
      })(roots, 0, false);
      return out;
    }
    function subToggle(r) {                         // Pfeil zum Auf-/Zuklappen der Unteraufgaben (Tabelle/Liste)
      var w = el('span', 'sub-ind'); w.style.width = (r._depth || 0) * 1.1 + 'rem';
      var box = el('span', 'sub-wrap'); box.appendChild(w);
      if (r._kids) {
        var closed = (DB.subClosed || {})[r.id], b = el('button', 'sub-tg', closed ? '▸' : '▾'); b.type = 'button';
        b.setAttribute('aria-expanded', closed ? 'false' : 'true'); b.setAttribute('aria-label', T('{n} Unteraufgaben', { n: r._kids }));
        b.addEventListener('click', function (e) { e.stopPropagation(); DB.subClosed = DB.subClosed || {}; if (closed) delete DB.subClosed[r.id]; else DB.subClosed[r.id] = 1; renderDb(); });
        box.appendChild(b);
      } else if (curView().sub && curView().sub.mode === 'nested') box.appendChild(el('span', 'sub-tg sub-leaf', ''));
      return box;
    }
    function blockedMark(r) { var b = el('span', 'db-blocked', '⛔'); b.title = T('Blockiert – eine Abhängigkeit ist noch nicht erledigt'); b.setAttribute('aria-label', b.title); return b; }
    function eachGrouped(rows, onHead, onRow) {
      var g = curView().group && propById(curView().group);
      if (!groupable(g)) { var cv = curView(); (cv.sub && (cv.sub.mode === 'nested' || cv.sub.mode === 'parents_only') && (cv.type === 'table' || cv.type === 'list') ? nestRows(rows) : rows).forEach(onRow); return; }
      groupCols(rows, g, curView().group_status).forEach(function (c) { if (!c.rows.length) return; onHead(c.o, c.rows.length, g); c.rows.forEach(onRow); });
    }

    function headMenu(th, prop) {
      HK.openMenu(th, function (m) {
        if (ro()) {                                   // nur Lesen: sortieren geht (wird nicht gespeichert)
          m.appendChild(HK.menuLabel(prop ? prop.name : titleName()));
          var rp = prop ? prop.id : 'title';
          m.appendChild(HK.menuItem(T('Aufsteigend sortieren'), function () { setSort(rp, 'asc'); }, { ic: 'arrow-up' }));
          m.appendChild(HK.menuItem(T('Absteigend sortieren'), function () { setSort(rp, 'desc'); }, { ic: 'arrow-down' }));
          m.appendChild(el('div', 'menu-hint', T('Nur lesen – Änderungen an der Ansicht werden nicht gespeichert.')));
          return;
        }
        if (locked()) { m.appendChild(HK.menuLabel(T('🔒 Datenbank gesperrt'))); m.appendChild(el('div', 'menu-hint', T('Spalten und Ansichten sind geschützt – entsperren unter „⚙ Ansicht“.'))); return; }
        var name = el('input', 'menu-input'); name.type = 'text'; name.maxLength = 60; name.setAttribute('aria-label', T('Spaltenname'));
        name.value = prop ? prop.name : titleName();
        liveText(name, function (val) {
          val = val.trim(); if (!val) return;
          if (prop) prop.name = val; else DB.schema.title_name = val;
          saveSchemaSoon(); renderDb();
        }, function () { HK.closeMenu(); });
        m.appendChild(name);
        var pid = prop ? prop.id : 'title';
        m.appendChild(HK.menuItem(T('Aufsteigend sortieren'), function () { setSort(pid, 'asc'); }, { ic: 'arrow-up' }));
        m.appendChild(HK.menuItem(T('Absteigend sortieren'), function () { setSort(pid, 'desc'); }, { ic: 'arrow-down' }));
        if ((curView().sorts || []).length) m.appendChild(HK.menuItem(T('Sortierung aufheben'), function () { setSort(null); }, { ic: 'x' }));
        if (!prop) return;
        m.appendChild(el('div', 'menu-sep'));
        if (prop.type === 'calc') {                // Rechnung einstellen: A, B, Rechenart
          var nums = DB.schema.props.filter(function (x) { return x.type === 'number'; });
          if (!nums.length) m.appendChild(el('div', 'menu-hint', T('Lege erst zwei Zahlen-Spalten an (z. B. „Seiten“ und „Gelesen“).')));
          var cop = CALC_P.find(function (x) { return x[0] === (prop.op || 'div'); }) || CALC_P[0];
          m.appendChild(HK.menuItem(T('Rechnung'), null, { ic: 'sigma', hint: cop[1], sub: function (sm) {
            CALC_P.forEach(function (x) { sm.appendChild(HK.menuItem(x[1], function () { prop.op = x[0]; if (x[0] === 'pct' && !prop.fmt) prop.fmt = 'percent'; saveSchema().then(renderDb); }, { icon: x[2], on: x === cop })); });
          } }));
          ['a', 'b'].forEach(function (k) {
            var cur = nums.find(function (x) { return x.id === prop[k]; });
            m.appendChild(HK.menuItem(T('Zahl {k}', { k: k.toUpperCase() }), null, { icon: k.toUpperCase(), hint: cur ? cur.name : T('wählen'), sub: function (sm) {
              nums.forEach(function (x) { sm.appendChild(HK.menuItem(x.name, function () { prop[k] = x.id; saveSchema().then(renderDb); }, { ic: 'hash', on: x === cur })); });
            } }));
          });
        }
        if (prop.type === 'formula') {
          m.appendChild(HK.menuItem(T('Formel bearbeiten …'), function () { formulaEditor(prop); }, { ic: 'function', hint: prop.rtype ? fxTypeName(prop.rtype) : '' }));
        }
        if (prop.type === 'text' && prop.fx_hint) {   // 2.5 (Import, P2-E5): Notion-Formel/Rollup kam nur als Ergebnis (Text)
          m.appendChild(HK.menuItem(T('In Formel umwandeln …'), function () { formulaEditor(prop); }, { ic: 'function', hint: T('aus Import') }));
        }
        if (prop.type === 'rollup') rollupMenu(m, prop);
        if (prop.type === 'person') {              // 2.5: mehrere Personen, Mitteilung bei Zuweisung (je Eigenschaft)
          m.appendChild(HK.menuItem(T('Mehrere Personen'), function () { prop.multi = prop.multi === false; saveSchema().then(renderDb); }, { ic: 'users', on: prop.multi !== false }));
          m.appendChild(HK.menuItem(T('Eingetragene benachrichtigen'), function () { prop.notify = prop.notify === false; saveSchema().then(renderDb); }, { ic: 'bell', on: prop.notify !== false }));
        }
        if (prop.type === 'files') {
          m.appendChild(HK.menuItem(T('Höchstens'), null, { ic: 'hash', hint: String(prop.max || 10), sub: function (sm) {
            [1, 3, 5, 10, 20].forEach(function (n) { sm.appendChild(HK.menuItem(String(n), function () { prop.max = n; saveSchema().then(renderDb); }, { on: (prop.max || 10) === n })); });
          } }));
        }
        if (numLike(prop)) {
          var FMT = [['', T('Zahl'), 'i:hash'], ['percent', T('Prozent'), 'i:percent'], ['euro', T('Euro'), 'i:euro']], SHOW = [['', T('Nur Zahl'), 'i:hash'], ['bar', T('Balken (0–100)'), 'i:progress'], ['ring', T('Ring (0–100)'), 'i:pie']];
          var cf = FMT.find(function (f) { return f[0] === (prop.fmt || ''); }), cs = SHOW.find(function (f) { return f[0] === (prop.show || ''); });
          m.appendChild(HK.menuItem(T('Zahlenformat'), null, { ic: 'percent', hint: cf[1], sub: function (sm) {
            FMT.forEach(function (f) { sm.appendChild(HK.menuItem(f[1], function () { if (f[0]) prop.fmt = f[0]; else delete prop.fmt; saveSchema().then(renderDb); }, { icon: f[2], on: f === cf })); });
          } }));
          m.appendChild(HK.menuItem(T('Anzeigen als'), null, { ic: 'pie', hint: cs[1], sub: function (sm) {
            SHOW.forEach(function (f) { sm.appendChild(HK.menuItem(f[1], function () { if (f[0]) prop.show = f[0]; else delete prop.show; saveSchema().then(renderDb); }, { icon: f[2], on: f === cs })); });
          } }));
        }
        if (prop.type === 'select') {              // 2.5: Status = Auswahl mit Gruppen (Zu erledigen / In Arbeit / Erledigt)
          m.appendChild(HK.menuItem(T('Als Status (Gruppen)'), function () {
            if (prop.status) delete prop.status; else { prop.status = true; autoGroups(prop); }
            saveSchema().then(renderDb);
          }, { ic: 'status', on: !!prop.status, hint: prop.status ? T('an') : '' }));
          if (prop.status) {
            m.appendChild(HK.menuItem(T('Gruppen zuordnen'), null, { ic: 'circle', sub: function (sm) {
              (prop.options || []).forEach(function (o) {
                var line = el('div', 'vs-row sg-row'); line.appendChild(optChip(o));
                var gs = el('select', 'flt-val'); gs.setAttribute('aria-label', T('Gruppe von {name}', { name: o.name }));
                [['todo', '○ ' + T('Zu erledigen')], ['doing', '◐ ' + T('In Arbeit')], ['done', '● ' + T('Erledigt')]].forEach(function (x) { var op = el('option', null, x[1]); op.value = x[0]; gs.appendChild(op); });
                gs.value = o.group || 'todo';
                gs.addEventListener('change', function () { o.group = gs.value; saveSchema().then(renderDb); });
                line.appendChild(gs); sm.appendChild(line);
              });
              if (!(prop.options || []).length) sm.appendChild(el('div', 'menu-hint', T('Noch keine Optionen – Namen eintippen.')));
            } }));
          }
        }
        if (prop.type === 'date') {                // 2.5 (datetime1): Uhrzeit und Zeitraum
          m.appendChild(HK.menuItem(T('Mit Uhrzeit'), function () { if (prop.time) delete prop.time; else prop.time = true; saveSchema().then(renderDb); }, { ic: 'clock', on: !!prop.time }));
          m.appendChild(HK.menuItem(T('Zeitraum (Beginn und Ende)'), function () { if (prop.range) delete prop.range; else prop.range = true; saveSchema().then(renderDb); }, { ic: 'range', on: !!prop.range }));
        }
        if (prop.type === 'relation') {
          var tgt = byId(prop.target);
          m.appendChild(HK.menuItem(T('Zweiseitig'), function () {
            if (prop.pair && !confirm(T('Zweiseitig ausschalten? Die Gegenspalte in „{db}“ wird samt ihren Einträgen entfernt.', { db: label(tgt || {}) }))) return;
            prop.two_way = !prop.pair;
            saveSchema().then(loadDb).then(function () { refreshDbViews(prop.target); });
          }, { ic: 'swap', on: !!prop.pair, hint: prop.pair ? T('auch in {db}', { db: label(tgt || {}) }) : '' }));
          m.appendChild(HK.menuItem(T('Verknüpft mit'), null, { ic: 'relation', hint: label(byId(prop.target) || {}), subSearch: T('Datenbank suchen …'), sub: function (sm) {
            S.pages.filter(function (d) { return d.kind === 'database'; }).forEach(function (d) {
              sm.appendChild(HK.menuItem(label(d), function () {
                if (d.id === prop.target) return;
                if (!confirm(T('Relation auf „{db}“ umstellen? Bisherige Verknüpfungen dieser Spalte werden entfernt.', { db: label(d) }))) return;
                prop.target = d.id; prop.two_way = true; DB.rows.forEach(function (r) { delete r.props[prop.id]; });
                saveSchema().then(function () { return Promise.all(DB.rows.map(function (r) { return api('PATCH', '/api/notes/' + r.id, { props: (function () { var x = {}; x[prop.id] = null; return x; })() }).catch(function () {}); })); }).then(loadDb);
              }, { icon: ti(d.icon) || '🗃️', on: d.id === prop.target }));
            });
          } }));
        }
        m.appendChild(HK.menuItem(T('Typ'), null, { icon: typeIc(prop), hint: TYPES[prop.type][0], sub: function (sm) {
          Object.keys(TYPES).forEach(function (t) {
            sm.appendChild(HK.menuItem(TYPES[t][0], function () {
              if (t === prop.type) return;
              if (!confirm(T('Typ von „{name}“ zu {type} ändern? Werte, die nicht passen, werden entfernt.', { name: prop.name, type: TYPES[t][0] }))) return;
              prop.type = t; if ((t === 'select' || t === 'multi_select') && !prop.options) prop.options = [];
              if (t === 'relation' && !prop.target) prop.target = (S.pages.find(function (d) { return d.kind === 'database' && d.id !== DB.id; }) || { id: DB.id }).id;
              saveSchema().then(loadDb);
            }, { icon: typeIc(t), on: t === prop.type }));
          });
        } }));
        m.appendChild(el('div', 'menu-sep'));
        m.appendChild(HK.menuItem(T('Spalte löschen'), function () {
          if (!confirm(T('Spalte „{name}“ samt allen Werten löschen?', { name: prop.name }))) return;
          DB.schema.props = DB.schema.props.filter(function (p) { return p.id !== prop.id; });
          saveSchema().then(loadDb);
        }, { ic: 'trash', danger: true }));
      });
    }
    function fxTypeName(rt) { return { number: T('Zahl'), text: T('Text'), checkbox: T('Häkchen'), date: T('Datum'), list: T('Liste') }[rt] || ''; }
    // Rollup: ueber welche Relation, welche Eigenschaft der Ziel-Datenbank, welche Rechnung
    function rollupMenu(m, prop) {
      var rels = DB.schema.props.filter(function (x) { return x.type === 'relation'; }), rel = rels.find(function (x) { return x.id === prop.rel; });
      m.appendChild(HK.menuItem(T('Relation'), null, { ic: 'relation', hint: rel ? rel.name : T('wählen'), sub: function (sm) {
        if (!rels.length) sm.appendChild(el('div', 'menu-hint', T('Für ein Rollup braucht die Datenbank erst eine Relation.')));
        rels.forEach(function (x) { sm.appendChild(HK.menuItem(x.name, function () { prop.rel = x.id; prop.target = 'title'; saveSchema().then(loadDb); }, { on: x === rel })); });
      } }));
      if (rel) {
        m.appendChild(HK.menuItem(T('Eigenschaft'), null, { ic: 'text', hint: prop.target && prop.target !== 'title' ? '' : T('Name'), sub: function (sm) {
          sm.appendChild(el('div', 'menu-hint', T('Lade …')));
          rollupTargets(rel.target).then(function (ps) {
            sm.textContent = '';
            [{ id: 'title', name: T('Name'), type: 'text' }].concat(ps).forEach(function (x) {
              if (x.type === 'rollup') return;              // Etappe 1: kein Rollup eines Rollups (keine Ketten ueber Datenbanken)
              sm.appendChild(HK.menuItem(x.name, function () { prop.target = x.id; saveSchema().then(loadDb); }, { icon: typeIc(x), on: (prop.target || 'title') === x.id }));
            });
          });
        } }));
      }
      var fns = ['show', 'count', 'filled', 'empty', 'pct_filled', 'unique', 'sum', 'avg', 'median', 'min', 'max', 'range', 'checked', 'unchecked', 'pct_checked', 'earliest', 'latest'];
      var RN = Object.assign({ show: T('Original anzeigen') }, CALC_NAMES);
      m.appendChild(HK.menuItem(T('Berechnen'), null, { ic: 'sigma', hint: RN[prop.fn || 'count'], sub: function (sm) {
        fns.forEach(function (f) { sm.appendChild(HK.menuItem(RN[f], function () { prop.fn = f; saveSchema().then(loadDb); }, { on: (prop.fn || 'count') === f })); });
      } }));
    }
    function rollupTargets(dbid) {                 // Eigenschaften der Ziel-Datenbank (nur Lesen noetig)
      return api('GET', '/api/notes/' + dbid + '/rows?limit=1').then(function (r) { return ((r.schema || {}).props || []); }).catch(function () { return []; });
    }
    // Formel-Editor: Namen statt IDs, Pruefung + Vorschau vom Server (POST .../formula/check), Speichern ins Schema
    function formulaEditor(prop) {
      if (ro()) return;
      if (locked()) { lockedHint(); return; }
      var dbid = DB.id;
      openModal(T('Formel: {name}', { name: prop.name }), function (body) {
        body.classList.add('fx-ed');
        var ta = el('textarea', 'fx-in'); ta.rows = 5; ta.spellcheck = false; ta.maxLength = 4000; ta.setAttribute('aria-label', T('Formel'));
        ta.placeholder = 'if(prop("Menge") > 0, prop("Preis") * prop("Menge"), 0)';
        var st = el('div', 'fx-status'), pv = el('div', 'fx-prev'), help = el('div', 'fx-help');
        var props = el('div', 'fx-props');
        props.appendChild(el('span', 'fx-lbl', T('Eigenschaften:')));
        [{ name: titleName() }].concat(DB.schema.props.filter(function (x) { return x.id !== prop.id; })).forEach(function (x) {
          var b = el('button', 'fx-chip', x.name); b.type = 'button';
          b.addEventListener('click', function () { ins('prop("' + String(x.name).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '")'); });
          props.appendChild(b);
        });
        help.appendChild(el('span', 'fx-lbl', T('Beispiele:')));
        ['if(prop("…") > 0, "ja", "nein")', 'formatDate(prop("…"), "dddd")', 'dateBetween(prop("…"), today(), "days")', 'round(prop("…") * 1.19, 2)', 'prop("…").length()', 'prop("…") - prev(prop("…"), prop("…"))', 'cumsum(prop("…"), prop("…"))'].forEach(function (x) {
          var b = el('button', 'fx-chip fx-ex', x); b.type = 'button'; b.addEventListener('click', function () { ins(x); }); help.appendChild(b);
        });
        function ins(x) { var a = ta.selectionStart || 0, e = ta.selectionEnd || 0; ta.value = ta.value.slice(0, a) + x + ta.value.slice(e); ta.focus(); ta.selectionStart = ta.selectionEnd = a + x.length; check(); }
        var save = el('button', 'btn btn-primary fx-save', T('Speichern')); save.type = 'button';
        var foot = el('div', 'fx-foot'); foot.appendChild(save);
        body.appendChild(ta); body.appendChild(st); body.appendChild(props); body.appendChild(help); body.appendChild(el('div', 'fx-lbl', T('Vorschau (erste Einträge):'))); body.appendChild(pv); body.appendChild(foot);
        var seq = 0, tmr = null;
        function show(d) {
          st.textContent = ''; st.className = 'fx-status' + (d.ok ? ' ok' : ' bad');
          if (d.ok) st.textContent = '✓ ' + T('Ergebnis: {type}', { type: fxTypeName(d.rtype) || '–' });
          else if (d.error) {
            st.textContent = '⚠ ' + d.error.msg + ' (' + T('Zeichen {n}', { n: (d.error.pos || 0) + 1 }) + ')';
            try { ta.setSelectionRange(d.error.pos, Math.min(ta.value.length, d.error.pos + 1)); } catch (e) { /* egal */ }
          }
          pv.textContent = '';
          (d.preview || []).forEach(function (x) {
            var line = el('div', 'fx-prow'); line.appendChild(el('span', 'fx-pt', x.title || T('Unbenannt')));
            var fake = { rtype: d.rtype, fmt: prop.fmt, id: prop.id }, val = x.error ? el('span', 'fx-err', T('#Fehler')) : el('span', 'fx-pv', fxText(fake, x.value) || '–');
            if (x.error) val.title = FX_ERR[x.error] || '';
            line.appendChild(val); pv.appendChild(line);
          });
          if (d.ok && !(d.preview || []).length) pv.appendChild(el('div', 'menu-hint', T('Noch keine Einträge.')));
        }
        function check() {
          clearTimeout(tmr);
          tmr = setTimeout(function () {
            var my = ++seq;
            api('POST', '/api/notes/' + dbid + '/formula/check', { expr: ta.value, pid: prop.id, names: true }).then(function (d) {
              if (my !== seq) return; show(d);
            }).catch(function (err) { if (my === seq) { st.className = 'fx-status bad'; st.textContent = err.message; } });
          }, 250);
        }
        ta.addEventListener('input', check);
        ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save.click(); } });
        save.addEventListener('click', function () {
          api('POST', '/api/notes/' + dbid + '/formula/check', { expr: ta.value, pid: prop.id, names: true }).then(function (d) {
            show(d);
            if (!d.ok) return;
            if (prop.type !== 'formula') {            // "In Formel umwandeln" (Import): bisherige Textwerte werden ersetzt
              if (!confirm(T('„{name}“ in eine Formel umwandeln? Die übernommenen Textwerte werden durch das Ergebnis der Formel ersetzt.', { name: prop.name }))) return;
              prop.type = 'formula'; delete prop.fx_hint;
            }
            prop.expr = d.expr; prop.rtype = d.rtype;
            return saveSchema().then(function () { closeModal(); return loadDb(); });
          }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
        });
        // gespeicherte Formel (IDs) mit Namen anzeigen: der Server uebersetzt (display)
        if (prop.expr) {
          api('POST', '/api/notes/' + dbid + '/formula/check', { expr: prop.expr, pid: prop.id, names: false }).then(function (d) {
            ta.value = d.display != null ? d.display : prop.expr; show(d);
          }).catch(function () { ta.value = prop.expr; });
        } else check();
        setTimeout(function () { ta.focus(); }, 0);
      });
    }
    function addColumn(btn) {
      HK.openMenu(btn, function (m) {
        m.appendChild(HK.menuLabel(T('Neue Spalte')));
        Object.keys(TYPES).forEach(function (t) {
          if (t === 'relation') {
            m.appendChild(HK.menuItem(T('Relation'), null, { ic: 'relation', subSearch: T('Datenbank suchen …'), sub: function (sm) {
              sm.appendChild(HK.menuLabel(T('Verknüpfen mit …')));
              S.pages.filter(function (d) { return d.kind === 'database'; }).forEach(function (d) {
                sm.appendChild(HK.menuItem(label(d), function () {
                  DB.schema.props.push({ id: rid(), name: label(d), type: 'relation', target: d.id, two_way: true });
                  saveSchema().then(loadDb).then(function () { refreshDbViews(d.id); });
                }, { icon: ti(d.icon) || '🗃️', hint: d.id === DB.id ? T('diese Datenbank') : T('zweiseitig') }));
              });
            } }));
            return;
          }
          if ((t === 'person' || t === 'files') && remoteId(DB.id) && !remCap(byId(DB.id) || { id: DB.id }, 'dbx1')) return;   // aelterer Server
          m.appendChild(HK.menuItem(TYPES[t][0], function () {
            var p = { id: rid(), name: TYPES[t][0], type: t }; if (t === 'select' || t === 'multi_select') p.options = [];
            if (t === 'formula') { p.expr = ''; DB.schema.props.push(p); saveSchema().then(renderDb).then(function () { formulaEditor(p); }); return; }
            if (t === 'rollup') {
              var rl = DB.schema.props.find(function (x) { return x.type === 'relation'; });
              if (!rl) { HK.toast(T('Für ein Rollup braucht die Datenbank erst eine Relation.')); return; }
              p.rel = rl.id; p.target = 'title'; p.fn = 'count';
            }
            if (t === 'calc') {                      // Vorgabe wie Lesefortschritt: erste Zahl in % der zweiten, als Ring
              var ns = DB.schema.props.filter(function (x) { return x.type === 'number'; });
              p.name = T('Fortschritt'); p.op = 'pct'; p.fmt = 'percent'; p.show = 'ring';
              if (ns[0]) p.a = ns[0].id; if (ns[1]) p.b = ns[1].id;
            }
            DB.schema.props.push(p); saveSchema().then(renderDb);
          }, { icon: typeIc(t) }));
        });
      });
    }

    // Enter im Namen der letzten Zeile legt die naechste an. Was bis dahin weitergetippt wird, sammelt typeAhead
    // und landet danach im neuen Namen (sonst ging es verloren bzw. haengte sich an die alte Zeile).
    var typeAhead = null, tableV = null, FRESH = {};
    // 2686: Blaettern (view.page_size: 10/25/50/100, fehlt = alle). Der Browser hat alle Zeilen und alle Formelwerte (der Server
    // rechnet prev/next/cumsum ueber die ganze Menge) - hier wird nur der Ausschnitt der gefilterten, sortierten Liste gezeigt.
    // Die Rechenzeile (Summen) bleibt bei allen gefilterten Zeilen. Filter/Sortierung/Suche/Gruppierung aendern -> Seite 1.
    var PG = { sig: '', page: 0 }, pagerNode = null, pagerInfo = null;
    var PAGE_SIZES = [10, 25, 50, 100];
    function pageSize() {
      var v = curView();
      return (v.type === 'table' || v.type === 'list' || v.type === 'gallery') && PAGE_SIZES.indexOf(v.page_size) >= 0 ? v.page_size : 0;
    }
    // ids = Zeilen-IDs in Anzeigereihenfolge -> { a, b } (Zeilenbereich der Seite) oder null (nicht blaettern); setzt pagerNode
    function paging(ids) {
      pagerNode = null; pagerInfo = null;
      var go = DB.goRow; DB.goRow = null;               // nur beim naechsten Zeichnen gueltig (sonst springt spaeter eine alte Zeile)
      var size = pageSize(); if (!size) return null;
      var v = curView(), sig = JSON.stringify([v.id, v.type, v.filters || [], v.sorts || [], v.group || '', v.group_status || '', v.sub || '', size, DB.q || '']);
      if (sig !== PG.sig) { PG.sig = sig; PG.page = 0; }
      var n = ids.length, pages = Math.max(1, Math.ceil(n / size));
      if (go != null) { var k = ids.indexOf(go); if (k >= 0) PG.page = Math.floor(k / size); }   // neue Zeile: ihre Seite zeigen
      PG.page = Math.max(0, Math.min(PG.page, pages - 1));
      var a = PG.page * size, b = Math.min(n, a + size);
      pagerInfo = { page: PG.page, pages: pages, total: n };
      if (pages > 1) pagerNode = pagerBar(PG.page, pages, a, b, n);
      return { a: a, b: b };
    }
    function goPage(p) { PG.page = p; renderDb(); }
    function pagerBar(page, pages, a, b, n) {
      var bar = el('nav', 'db-pager'); bar.setAttribute('aria-label', T('Seiten'));
      function btn(txt, to, dis) {
        var x = el('button', 'btn btn-sm db-pg-btn', txt); x.type = 'button'; x.disabled = dis;
        x.addEventListener('click', function () { goPage(to); }); return x;
      }
      bar.appendChild(btn(T('‹ Zurück'), page - 1, page <= 0));
      var pos = el('span', 'db-pg-pos', T('Seite {n} von {m}', { n: page + 1, m: pages })); pos.setAttribute('aria-live', 'polite'); bar.appendChild(pos);
      bar.appendChild(btn(T('Weiter ›'), page + 1, page >= pages - 1));
      bar.appendChild(el('span', 'db-pg-range', T('{a}–{b} von {n}', { a: a + 1, b: b, n: n })));
      return bar;
    }
    // Eintraege (Gruppenkopf | Zeile) auf den Zeilenbereich der Seite kuerzen; ein Gruppenkopf bleibt, wenn eine Zeile der Gruppe auf der Seite steht
    function pageItems(all) {
      var ids = all.filter(function (it) { return it.r; }).map(function (it) { return it.r.id; });
      var pr = paging(ids); if (!pr) return all;
      var out = [], head = null, i = 0;
      all.forEach(function (it) {
        if (!it.r) { head = it; return; }
        if (i >= pr.a && i < pr.b) { if (head) { out.push(head); head = null; } out.push(it); }
        i++;
      });
      return out;
    }
    // Nr. 148: Esc im leeren Namen einer gerade angelegten, noch leeren Zeile nimmt sie wieder weg (Papierkorb)
    function dropFresh(r) {
      delete FRESH[r.id];
      return api('DELETE', '/api/notes/' + r.id).then(function () {
        DB.rows = DB.rows.filter(function (x) { return x.id !== r.id; });
        renderDb();
        var nb = BOX.querySelector('.db-new-row'); if (nb && !nb.hidden) nb.focus();
        return loadList();
      }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
    }
    function isBlankRow(r) {
      return !String(r.title || '').trim() && !Object.keys(r.props || {}).some(function (k) {
        var v = r.props[k]; return v != null && v !== '' && v !== false && !(Array.isArray(v) && !v.length);
      });
    }
    function defaultTpl() {                          // Standardvorlage (2.5), nur wenn es sie noch gibt
      var id = DB.schema && DB.schema.default_tpl;
      return id && (DB.templates || []).some(function (t) { return t.id === id; }) ? id : null;
    }
    function templatesUI() {
      manageTemplates({ db: DB.id,
        list: function () { return loadDb().then(function () { renderDb(); return DB.templates.slice(); }); },
        dflt: defaultTpl,
        setDflt: function (id) { if (id) DB.schema.default_tpl = id; else DB.schema.default_tpl = null; return saveSchema(); },
        changed: function () { refreshDbViews(DB.id); } });
    }
    function newRow(props, blankOnly) {
      if (ro()) return Promise.resolve();
      if (props instanceof Event) props = null;
      if (!props && !blankOnly && defaultTpl()) { typeAhead = null; return newFromTemplate(defaultTpl()); }   // Standardvorlage fuer "+ Neu" (R02: Tippsammler nicht haengen lassen)
      // Nr. 148: noch eine leere, gerade angelegte Zeile da ("+ Neu" mehrmals, Enter auf dem Knopf) -> dorthin statt noch einer
      var blank = !props && curView().type !== 'board' && DB.rows.filter(function (x) { return FRESH[x.id] && isBlankRow(x); })[0];
      var bi = blank && BOX.querySelector('tr[data-id="' + blank.id + '"] .db-title-in');
      if (bi) { typeAhead = null; bi.focus(); return Promise.resolve(); }
      return api('POST', '/api/notes', { parent_id: DB.id, title: '', props: props || undefined }).then(function (d) {
        DB.rows.push({ id: d.id, title: '', icon: '', props: props || {}, updated: d.updated, created: d.updated });
        FRESH[d.id] = true; wgSoon(); DB.goRow = d.id;
        renderDb();
        var inp = BOX.querySelector('tr[data-id="' + d.id + '"] .db-title-in');
        if (!inp && tableV) {                // lange Tabelle: neue Zeile ausserhalb des Ausschnitts -> einsetzen und hinscrollen
          var nd = tableV.reveal(tableV.indexOfRow(d.id)); inp = nd && nd.querySelector('.db-title-in');
        }
        if (inp) {
          inp.focus();
          if (typeAhead) { inp.value = typeAhead; inp.setSelectionRange(inp.value.length, inp.value.length); growTitle(inp); }
        }
        typeAhead = null;   // erst nach renderDb (die alte Zeile sammelt bis dahin)
        // Baum nicht komplett neu laden: Eintrag lokal ergaenzen (fremde Datenbank oder laufender Abgleich: wie bisher)
        var listed = addRowLocal(DB.id, d, '') ? Promise.resolve() : loadList();
        if (curView().type === 'board') {     // Board: neue Karte direkt als Seite oeffnen, Cursor im Titel
          return listed.then(function () { return openRowUI(d.id); })
            .then(function () { if ((curView().open || 'side') === 'page') $('pg-title').focus(); });   // im Peek setzt die Seite selbst den Cursor
        }
        return listed;
      }).catch(function (err) { typeAhead = null; HK.toast(T('Zeile nicht angelegt: {err}', { err: err.message })); });
    }

    function newFromTemplate(tid) {
      return api('POST', '/api/notes/' + tid + '/duplicate', { parent_id: DB.id }).then(function (d) {
        freshPut(d);
        return loadDb().then(function () { return loadList(); }).then(function () { return openRowUI(d.id); });   // Kopie ist keine Vorlage mehr
      }).catch(function (err) { HK.toast(T('Eintrag nicht angelegt: {err}', { err: err.message })); });
    }

    // Namen in Tabellen: Textfeld waechst mit dem Umbruch (wo der Browser field-sizing kann, macht er es selbst)
    var FIELD_SIZING = window.CSS && CSS.supports && CSS.supports('field-sizing', 'content');
    function growTitle(t) { if (FIELD_SIZING || !t.isConnected) return; t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; }
    function growTitles(root) { if (!FIELD_SIZING) [].forEach.call(root.querySelectorAll('textarea.db-title-in'), growTitle); }
    // Schatten am Rand, solange seitlich noch mehr Tabelle kommt (sonst wirkt sie abgeschnitten)
    function scrollHints(sc) {
      sc.addEventListener('scroll', function () { scrollHintQ(sc); }, { passive: true });
      if (SH_RO) SH_RO.observe(sc); else scrollHintQ(sc);      // ResizeObserver meldet sich nach observe() von selbst
    }

    function renderDb() {
      var box = BOX; box.textContent = ''; box.classList.toggle('db-ro', ro()); tableV = null; pagerNode = null; pagerInfo = null; renderGen++;
      if (OPTS.embedded && headOn('title')) box.appendChild(embedHead());
      if (OPTS.embedded) { box.setAttribute('role', 'region'); box.setAttribute('aria-label', label(byId(DB.id) || {})); }   // D09: Name auch ohne sichtbaren Titel
      box.appendChild(viewBar());
      var vt = curView().type;
      if (vt === 'board') { box.appendChild(renderBoard()); return; }
      if (vt === 'list') { var L = renderList(); box.appendChild(L); if (pagerNode) box.appendChild(pagerNode); if (L.vlist) L.vlist.update(); return; }
      if (vt === 'gallery') { box.appendChild(renderGallery()); if (pagerNode) box.appendChild(pagerNode); return; }
      if (vt === 'calendar') { box.appendChild(renderCalendar()); return; }
      if (vt === 'chart') { box.appendChild(renderChart()); return; }
      if (vt === 'timeline') { box.appendChild(renderTimeline()); return; }
      var scroll = el('div', 'db-scroll'), tb = el('table', 'db-table'), thead = el('thead'), hr = el('tr');
      var tv = curView(), vis = visibleProps(), widths = tv.widths || {}, cg = el('colgroup'), cols = {};
      tb.classList.toggle('db-wrap', !!tv.wrap);                 // 2.5: Zeilenumbruch (ganze Ansicht)
      tb.setAttribute('aria-label', tv.name || T('Tabelle'));      // A11Y-22: Tabelle mit Namen der Ansicht
      var wrapCols = {}; (tv.wrap_cols || []).forEach(function (k) { wrapCols[k] = 1; });
      var freeze = Math.min(tv.freeze || 0, vis.length + 1);     // 2.5: so viele Spalten ab links fixiert (inkl. Name)
      if (freeze) tb.classList.add('db-freeze');
      var base = {};                                 // gewuenschte Breiten (gespeichert bzw. Standard)
      function addCol(key, w) { var c = el('col'); cg.appendChild(c); if (key) { cols[key] = c; base[key] = w; } }
      addCol('title', widths.title || 260);
      vis.forEach(function (p) { addCol(p.id, widths[p.id] || 170); });
      addCol(null, 0); tb.appendChild(cg);           // letzte (leere) Spalte nimmt den Rest -> Tabelle fuellt die Breite
      // Passt die Tabelle nicht in den Platz (schmale Spalte, Handy), werden alle Spalten anteilig schmaler -
      // bis zu einer Mindestbreite; erst danach wird seitlich gescrollt
      function fit() {
        // zuerst die anderen Spalten (bis 90 px), erst danach den Namen (bis 150 px) - der Name soll lesbar bleiben
        var cw = scroll.clientWidth, keys = Object.keys(base), w = {}, sum = 44;
        keys.forEach(function (k) { w[k] = base[k]; sum += base[k]; });
        function shrink(list, min) {
          var over = sum - cw, room = 0;
          list.forEach(function (k) { room += Math.max(0, w[k] - min); });
          if (over <= 0 || !room) return;
          var f = Math.min(1, over / room);
          list.forEach(function (k) { var d = Math.floor(Math.max(0, w[k] - min) * f); w[k] -= d; sum -= d; });
        }
        if (cw) { shrink(keys.filter(function (k) { return k !== 'title'; }), 90); shrink(['title'], 200); }   // D02: Namen bleiben lesbar, die Tabelle scrollt waagrecht
        keys.forEach(function (k) { cols[k].style.width = w[k] + 'px'; });
        tb.style.minWidth = sum + 'px';
        stick(w);
      }
      function stick(w) {                         // fixierte Spalten: position:sticky mit berechnetem left (Breiten aus colgroup)
        if (!freeze) return;
        var keys = ['title'].concat(vis.map(function (p) { return p.id; })).slice(0, freeze), left = 0, lefts = [];
        keys.forEach(function (k) { lefts.push(left); left += w[k] || parseInt(cols[k].style.width, 10) || 0; });
        [].forEach.call(tb.querySelectorAll('tr'), function (tr) {
          var cells = tr.children; if (cells.length < 2 || (cells[0].colSpan || 1) > 1) return;
          for (var i = 0; i < keys.length && i < cells.length; i++) { cells[i].classList.add('db-fz'); cells[i].classList.toggle('db-fz-last', i === keys.length - 1); cells[i].style.left = lefts[i] + 'px'; }
        });
      }
      tb.hkStick = function () { var w = {}; Object.keys(cols).forEach(function (k) { w[k] = parseInt(cols[k].style.width, 10); }); stick(w); };
      fit();
      if (window.ResizeObserver) { var lastW = 0; new ResizeObserver(function () { if (scroll.clientWidth !== lastW) { lastW = scroll.clientWidth; fit(); growTitles(tb); } }).observe(scroll); }
      // Spaltenbreite ziehen (Rand rechts im Kopf), pro Ansicht gespeichert
      function resizer(th, key) {
        if (viewsLocked()) return;
        var h = el('span', 'db-rs'); h.title = T('Breite ziehen'); h.setAttribute('aria-hidden', 'true');
        h.addEventListener('click', function (e) { e.stopPropagation(); });
        h.addEventListener('pointerdown', function (e) {
          // Bewegung am ganzen Dokument verfolgen (kein setPointerCapture - das kann werfen und die Handler verhindern)
          e.preventDefault(); e.stopPropagation();
          var x0 = e.clientX, w0 = parseInt(cols[key].style.width, 10), t0 = parseInt(tb.style.minWidth, 10);
          document.body.classList.add('db-resizing');
          function mv(ev) { var w = Math.max(60, Math.min(800, w0 + ev.clientX - x0)); cols[key].style.width = w + 'px'; tb.style.minWidth = (t0 + w - w0) + 'px'; }
          function up() {
            document.removeEventListener('pointermove', mv); document.removeEventListener('pointerup', up);
            document.body.classList.remove('db-resizing');
            var w = parseInt(cols[key].style.width, 10); if (w === w0) return;
            base[key] = w; tv.widths = Object.assign({}, tv.widths || {}); tv.widths[key] = w; saveSchemaSoon(); if (freeze) tb.hkStick();
          }
          document.addEventListener('pointermove', mv); document.addEventListener('pointerup', up);
        });
        th.appendChild(h);
      }
      var th0 = el('th', 'db-th db-th-title'); th0.appendChild(typeIcEl('title')); th0.appendChild(document.createTextNode(' ' + titleName()));
      th0.tabIndex = 0; th0.addEventListener('click', function () { headMenu(th0, null); }); resizer(th0, 'title'); hr.appendChild(th0);
      vis.forEach(function (p) {
        var th = el('th', 'db-th'); th.tabIndex = 0; resizer(th, p.id);
        th.appendChild(typeIcEl(p)); th.appendChild(document.createTextNode(' ' + p.name));
        th.addEventListener('click', function () { headMenu(th, p); });
        th.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); headMenu(th, p); } });
        var srt = (tv.sorts || [])[0]; if (srt && srt.pid === p.id) th.setAttribute('aria-sort', srt.dir === 'desc' ? 'descending' : 'ascending');   // A11Y-22
        hr.appendChild(th);
      });
      var add = el('th', 'db-th db-th-add'); var ab = el('button', 'db-add-col', '+'); ab.type = 'button'; ab.title = T('Spalte hinzufügen');
      ab.setAttribute('aria-label', T('Spalte hinzufügen')); ab.addEventListener('click', function () { addColumn(ab); }); if (!locked() && !ro()) add.appendChild(ab); hr.appendChild(add);
      thead.appendChild(hr); tb.appendChild(thead);
      var body = el('tbody'), items = [], V = null, all = [];
      // Eintraege (Gruppenkopf | Zeile) erst sammeln: kurze Tabellen setzen alle ein, lange nur den Ausschnitt (vlist)
      eachGrouped(sortedRows(), function (o, n, g) { all.push({ o: o, n: n, g: g }); }, function (r) { all.push({ r: r }); });
      items = pageItems(all);
      function mkHead(it) {
        var gr = el('tr', 'db-grow'), gd = el('td'); gd.colSpan = vis.length + 2;
        gd.appendChild(it.o ? groupChip(it.o, it.g) : el('span', 'board-none', T('Ohne {name}', { name: it.g.name }))); gd.appendChild(el('span', 'board-n', String(it.n)));
        gr.appendChild(gd); return gr;
      }
      function mkRow(r, idx) {
        var tr = tint(el('tr', 'db-row'), r); tr.dataset.id = r.id;
        var td = el('td', 'db-cell db-title'), ti = el('textarea', 'db-title-in'); ti.rows = 1; ti.maxLength = 200; ti.value = r.title; ti.placeholder = (!r.title && (freshGet(r.id) || {}).ph) || T('Unbenannt');   // Textfeld: lange Namen brechen um
        ti.readOnly = ro();
        ti.setAttribute('aria-label', T('Name'));
        var start = r.title;
        function commitTitle() {
          if (ti.value === start || ro()) return; start = ti.value;
          // sofort lokal uebernehmen: ein gleich folgendes renderDb (naechste Zeile per Enter) zeigt sonst den alten Namen
          var prev = r.title; r.title = ti.value.trim(); var p = byId(r.id); if (p) p.title = r.title;
          api('PATCH', '/api/notes/' + r.id, { title: ti.value }).then(rowDepSoon)
            .catch(function (err) { r.title = prev; if (p) p.title = prev; HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
        }
        ti.addEventListener('blur', commitTitle);
        // Enter: speichern und weiter in die naechste Zeile; in der letzten Zeile (mit Namen) eine neue anlegen.
        // Der Fokus bleibt immer in einem Namensfeld - frueher landete er auf <body> und Weitergetipptes ging verloren.
        ti.addEventListener('keydown', function (e) {
          if (e.key === 'Escape' && !e.isComposing && FRESH[r.id] && !ti.value.trim() && isBlankRow(r) && typeAhead === null && !ro()) {
            e.preventDefault(); e.stopPropagation(); dropFresh(r); return;
          }
          if (e.key !== 'Enter' || e.isComposing) return;
          e.preventDefault();
          if (typeAhead !== null) return;                       // naechste Zeile entsteht gerade
          commitTitle();
          var nx;
          if (V) { var j = idx + 1; while (j < items.length && !items[j].r) j++; nx = V.reveal(j); }     // naechste Zeile, auch ausserhalb des Ausschnitts
          else { var rows = [].slice.call(body.querySelectorAll('tr.db-row')); nx = rows[rows.indexOf(tr) + 1]; }
          var ni = nx && nx.querySelector('.db-title-in');
          if (ni) { ni.focus(); ni.setSelectionRange(ni.value.length, ni.value.length); return; }
          if (pagerInfo && pagerInfo.page < pagerInfo.pages - 1) {      // 2686: letzte Zeile der Seite -> naechste Seite, erste Zeile
            goPage(pagerInfo.page + 1); var f1 = BOX.querySelector('.db-title-in'); if (f1) f1.focus(); return;
          }
          if (!ti.value.trim()) return;                          // leere letzte Zeile: einfach stehen bleiben
          typeAhead = ''; newRow();
        });
        ti.addEventListener('beforeinput', function (e) {      // waehrend die neue Zeile entsteht: Getipptes sammeln
          if (typeAhead === null) return;
          e.preventDefault();
          if (e.data && /^insert/.test(e.inputType) && e.inputType !== 'insertLineBreak' && e.inputType !== 'insertParagraph') typeAhead += e.data;
        });
        ti.addEventListener('input', function () { if (/\n/.test(ti.value)) ti.value = ti.value.replace(/\s*\n\s*/g, ' '); growTitle(ti); });
        var ob = el('button', 'db-open', T('Öffnen')); ob.type = 'button'; ob.title = T('Als Seite öffnen');
        ob.addEventListener('click', function () { openRowUI(r.id); });
        var tw = el('div', 'db-title-wrap');
        if (tv.sub && tv.sub.mode === 'nested' && !tv.group) { tw.appendChild(subToggle(r)); if (!r._match) tr.classList.add('db-row-ctx'); }
        if (r.blocked) tw.appendChild(blockedMark(r));
        if (r.icon) tw.appendChild(icoNode(r.icon, '', 'db-row-icon'));
        tw.appendChild(ti); tw.appendChild(ob); td.appendChild(tw); tr.appendChild(td);
        if (wrapCols.title) td.classList.add('db-wrapc');
        vis.forEach(function (p) {
          var c = el('td', 'db-cell' + (wrapCols[p.id] ? ' db-wrapc' : '')); c.appendChild(valueEditor(p, r, function () {
            var cv = curView();   // betrifft die Aenderung Sortierung/Filter -> neu aufbauen, sonst nur die Zelle
            if ((cv.sorts || []).some(function (s) { return s.pid === p.id; }) || cv.group === p.id || (cv.filters || []).some(function (f) { return f.pid === p.id; })) renderDb(); else refreshCell(c, p, r);
          }));
          tr.appendChild(c);
        });
        tr.appendChild(el('td', 'db-cell db-cell-pad'));
        return tr;
      }
      function mkItem(i) { var it = items[i]; return it.r ? mkRow(it.r, i) : mkHead(it); }
      if (items.length >= VLIST_MIN) {
        V = vlist(body, items.length, mkItem, function (i) { var it = items[i]; return tv.id + ':' + (it.r ? it.r.id : 'g:' + (it.o ? it.o.id : '')); },
          function (px) {
            var p = el('tr', 'db-vpad'), d = el('td'); d.colSpan = vis.length + 2; d.style.height = px + 'px'; d.style.padding = '0'; d.style.border = '0';
            p.setAttribute('aria-hidden', 'true'); p.appendChild(d); return p;
          }, null, DB.vh || (DB.vh = new Map()), function (nodes) { nodes.forEach(function (n) { growTitles(n); }); if (freeze) tb.hkStick(); });
        V.indexOfRow = function (id) { for (var i = 0; i < items.length; i++) if (items[i].r && items[i].r.id === id) return i; return -1; };
      } else items.forEach(function (it, i) { body.appendChild(mkItem(i)); });
      if (!items.some(function (it) { return it.r; })) {     // 2031: leer - was hier erscheint und der naechste Schritt
        var er = el('tr', 'db-empty-row'), ed = el('td'); ed.colSpan = vis.length + 2;
        ed.appendChild(HK.empty(DB.rows.length
          ? { small: true, text: T('Kein Eintrag passt zu den Filtern dieser Ansicht.') }
          : { small: true, text: T('Noch keine Einträge. Jeder Eintrag ist eine eigene Seite mit den Eigenschaften dieser Spalten.'),
              action: ro() ? null : { label: T('+ Neuer Eintrag'), run: function () { newRow(); } } }));
        er.appendChild(ed); body.appendChild(er);
      }
      tableV = V;
      tb.dataset.rows = String(items.filter(function (it) { return it.r; }).length);   // Anzahl Zeilen (auch ausserhalb des Ausschnitts)
      tb.appendChild(body);
      var tf = el('tfoot'), fr = el('tr'), fd = el('td'); fd.colSpan = vis.length + 2;
      var nr = el('button', 'db-new-row', T('+ Neu')); nr.type = 'button'; nr.addEventListener('click', newRow); nr.hidden = ro();
      fd.appendChild(nr); fr.appendChild(fd); tf.appendChild(fr); tf.appendChild(calcRow(vis, tv)); tb.appendChild(tf);
      scroll.appendChild(tb); box.appendChild(scroll); scrollHints(scroll); if (pagerNode) box.appendChild(pagerNode);
      if (V) V.update();
      if (freeze) tb.hkStick();
    }
    // --- Fusszeile: Berechnung je Spalte (Anzahl, Summe, Durchschnitt, % angehakt ...) - pro Ansicht gespeichert
    var CALC_NAMES = { count: T('Anzahl'), filled: T('Ausgefüllt'), empty: T('Leer'), pct_filled: T('% ausgefüllt'), unique: T('Verschiedene'),
      sum: T('Summe'), avg: T('Durchschnitt'), median: T('Median'), min: T('Min'), max: T('Max'), range: T('Spanne'),
      checked: T('Angehakt'), unchecked: T('Nicht angehakt'), pct_checked: T('% angehakt'), earliest: T('Frühestes'), latest: T('Spätestes') };
    function calcOps(p) {
      var t = p ? (p.type === 'calc' ? 'number' : isFx(p) ? ({ number: 'number', checkbox: 'checkbox', date: 'date' }[p.rtype] || 'text') : p.type) : 'text';
      if (t === 'checkbox') return ['count', 'checked', 'unchecked', 'pct_checked'];
      var o = ['count', 'filled', 'empty', 'pct_filled', 'unique'];
      if (t === 'number') o = o.concat(['sum', 'avg', 'median', 'min', 'max', 'range']);
      if (t === 'date' || AUTO[t]) o = o.concat(['earliest', 'latest']);
      return o;
    }
    var fCalcDay = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: 'numeric', month: 'short', year: 'numeric' });
    function calcValue(op, p, rows) {
      var cv = calcVals(p, rows), vals = cv.vals, nums = cv.nums;
      function isEmpty(v) { return v == null || v === '' || v === false || (Array.isArray(v) && !v.length); }
      var n = vals.length, filled = vals.filter(function (v) { return !isEmpty(v); });
      function fmt(x) { x = Math.round(x * 100) / 100; return numLike(p) ? numText(p, x) : fNum.format(x); }
      function pct(a) { return n ? pctText(a / n * 100) : '–'; }
      function sum() { return nums.reduce(function (a, b) { return a + b; }, 0); }
      var days = filled.filter(function (v) { return typeof v === 'string' && /^\d{4}-\d{2}-\d{2}/.test(v); }).map(function (v) { return v.slice(0, 10); }).sort();
      function day(s) { var q = s.split('-'); return fCalcDay.format(new Date(+q[0], +q[1] - 1, +q[2])); }
      switch (op) {
        case 'count': return String(n);
        case 'filled': return String(filled.length);
        case 'empty': return String(n - filled.length);
        case 'pct_filled': return pct(filled.length);
        case 'unique': var u = {}; filled.forEach(function (v) { (Array.isArray(v) ? v : [v]).forEach(function (x) { u[String(x)] = 1; }); }); return String(Object.keys(u).length);
        case 'sum': return nums.length ? fmt(sum()) : '–';
        case 'avg': return nums.length ? fmt(sum() / nums.length) : '–';
        case 'median': if (!nums.length) return '–'; var s = nums.slice().sort(function (a, b) { return a - b; }), m = s.length >> 1; return fmt(s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2);
        case 'min': return nums.length ? fmt(Math.min.apply(null, nums)) : '–';
        case 'max': return nums.length ? fmt(Math.max.apply(null, nums)) : '–';
        case 'range': return nums.length ? fmt(Math.max.apply(null, nums) - Math.min.apply(null, nums)) : '–';
        case 'checked': return String(vals.filter(function (v) { return v === true; }).length);
        case 'unchecked': return String(vals.filter(function (v) { return v !== true; }).length);
        case 'pct_checked': return pct(vals.filter(function (v) { return v === true; }).length);
        case 'earliest': return days.length ? day(days[0]) : '–';
        case 'latest': return days.length ? day(days[days.length - 1]) : '–';
      }
      return '';
    }
    function calcRow(vis, tv) {
      var tr = el('tr', 'db-calc-row'), rows = sortedRows(), calcs = tv.calcs || {};
      [null].concat(vis).forEach(function (p) {
        var key = p ? p.id : 'title', op = calcs[key], td = el('td', 'db-calc');
        var b = el('button', 'db-calc-b' + (op ? ' on' : '')); b.type = 'button';
        if (op) { b.appendChild(el('span', 'db-calc-n', CALC_NAMES[op])); b.appendChild(el('span', 'db-calc-v', calcValue(op, p, rows))); }
        else b.textContent = T('Berechnen ▾');
        b.addEventListener('click', function () {
          if (viewsLocked()) { lockedHint(); return; }
          HK.openMenu(b, function (m) {
            function set(o) { var c = Object.assign({}, tv.calcs || {}); if (o) c[key] = o; else delete c[key]; if (Object.keys(c).length) tv.calcs = c; else delete tv.calcs; saveSchemaSoon(); renderDb(); }
            m.appendChild(HK.menuItem(T('Keine'), function () { set(null); }, { on: !op }));
            calcOps(p).forEach(function (o) { m.appendChild(HK.menuItem(CALC_NAMES[o], function () { set(o); }, { on: op === o, hint: calcValue(o, p, rows) })); });
          });
        });
        td.appendChild(b); tr.appendChild(td);
      });
      tr.appendChild(el('td', 'db-calc'));
      return tr;
    }
    function refreshCell(cell, p, r) { cell.textContent = ''; cell.appendChild(valueEditor(p, r, function () { refreshCell(cell, p, r); })); }

    var TZQ = (function () { try { var z = Intl.DateTimeFormat().resolvedOptions().timeZone; return z ? '?tz=' + encodeURIComponent(z) : ''; } catch (e) { return ''; } })();
    function loadDb() {   // tz: Formeln mit today()/now()/Datum rechnet der Server in der Zeitzone des Browsers
      return api('GET', '/api/notes/' + DB.id + '/rows' + TZQ).then(function (d) {
        DB.schema = d.schema; DB.rows = d.rows; DB.templates = d.templates || []; ensureViews(); DB.snap = JSON.stringify(DB.schema);
        addPeople(d.people); DB.unsupported = d.unsupported || [];
        DB.role = d.role || 'owner';
        if (OPTS.getViews) {
          var had = (OPTS.getViews() || []).length; DB.localViews = initLocalViews();
          // einmalig im Block ablegen -> ab jetzt unabhaengig. Still (initial): kein Speichern nur durchs Oeffnen, die
          // Ansichten gehen mit der naechsten echten Aenderung mit (T6: auch bei langsamer Antwort nach S.loading)
          if (!had && OPTS.saveViews) OPTS.saveViews(DB.localViews, true);
        }
        renderDb();
        taskHint();
      }).catch(function (err) { HK.toast(T('Datenbank nicht geladen: {err}', { err: err.message })); });
    }

    // 2.5 (Paket 7): einmaliger Hinweis fuer Datenbanken, die nach Aufgaben aussehen (z. B. aeltere Instanzen der Vorlage
    // "Aufgaben & Projekte": Status bzw. Auswahl mit "erledigt" und ein Datum), aber noch keine Aufgabenquelle sind
    function taskHint() {
      if (DB.id <= 0 || DB.schema.tasks || (DB.role !== 'owner' && DB.role !== 'edit') || HK.store('hk-tasksrc-hint-' + DB.id)) return;
      // nur einfache Auswahl (alte Vorlagen-Instanzen) mit "erledigt", ein Datum und schon Eintraege - nicht jede neue Datenbank
      var ps = DB.schema.props || [], word = /erledigt|fertig|done|complete|hecho|listo|готов|выполн|เสร็จ/i;
      var done = ps.some(function (p) { return p.type === 'select' && !p.status && (p.options || []).some(function (o) { return word.test(o.name + ' ' + o.id); }); });
      if (!done || !ps.some(function (p) { return p.type === 'date'; }) || !(DB.rows || []).length) return;
      HK.store('hk-tasksrc-hint-' + DB.id, '1');
      var id = DB.id, sch = DB.schema;
      HK.toast(T('„{name}“ sieht nach Aufgaben aus. Sollen offene Einträge in deiner Aufgabenliste erscheinen?', { name: label(byId(id) || {}) }),
        T('Einrichten …'), function () { taskSourceDialog(id, sch, loadDb); }, 12000);
    }

    // Eigenschaften-Bereich oben auf einer Zeilen-Seite
    function titleName() { return DB.schema.title_name || T('Name'); }
    function fprop(pid) { return pid === 'title' ? { id: 'title', name: titleName(), type: 'text' } : propById(pid); }

    function ensureViews() {
      if (!DB.schema.views || !DB.schema.views.length) {
        var v = { id: 'tabelle', name: T('Tabelle'), type: 'table' };
        try { var old = JSON.parse(HK.store('hk-db-sort-' + DB.id) || 'null'); if (old) v.sort = old; } catch (e) { /* alte Sortierung egal */ }
        DB.schema.views = [v];
      }
    }
    function curView() {
      var id = OPTS.getView ? OPTS.getView() : HK.store('hk-db-view-' + DB.id);
      var v = views().find(function (x) { return x.id === id; }) || views()[0];
      if (v && v.sort) { if (!v.sorts) v.sorts = [v.sort]; delete v.sort; }   // altes Einzelfeld -> Liste
      return v;
    }
    var saveT = null, searchT = null;
    // Ansicht-Einstellungen (wie Notions "View settings")
    function viewSettings(anchor) {
      var v = curView();
      HK.openMenu(anchor, function (m) {
        var box = el('div', 'flt-box vs');
        function commit() { saveSchemaSoon(); renderDb(); draw(); }
        function sec(txt) { box.appendChild(el('div', 'menu-label', txt)); }
        function row(lbl, ctrl) { var l = el('label', 'vs-row'); l.appendChild(el('span', 'vs-lbl', lbl)); l.appendChild(ctrl); box.appendChild(l); }
        function sel(opts, val, fn) {
          var s = el('select', 'flt-val'); opts.forEach(function (o) { var e = el('option', null, o[1]); e.value = o[0]; s.appendChild(e); });
          s.value = val == null ? '' : String(val); s.addEventListener('change', function () { fn(s.value); }); return s;
        }
        function propOpts(withTitle) { return (withTitle ? [['title', titleName()]] : []).concat(DB.schema.props.map(function (p) { return [p.id, p.name]; })); }
        function draw() {
          box.textContent = '';
          if (OPTS.embedded && OPTS.setHead) {           // eingebetteter Block: Kopf ein-/ausblenden (gilt nur fuer diesen Block)
            sec(T('Dieser Block'));
            [['title', T('Datenbanktitel anzeigen')], ['tabs', T('Ansichts-Reiter anzeigen')]].forEach(function (h) {
              var l = el('label', 'vs-row vs-check'), cb = el('input'); cb.type = 'checkbox'; cb.checked = headOn(h[0]);
              cb.addEventListener('change', function () { OPTS.setHead(h[0], cb.checked); renderDb(); draw(); });
              l.appendChild(cb); l.appendChild(el('span', 'vs-lbl', h[1])); box.appendChild(l);
            });
          }
          if (DB.role === 'owner') {    // Vorlagen der Datenbank (2.5): auch erreichbar, wenn es noch keine gibt - eigener Abschnitt (D10)
            if (OPTS.embedded && OPTS.setHead) sec(T('Vorlagen'));
            var tb = el('button', 'menu-item vs-tpl', '📐 ' + T('Vorlagen verwalten …') + ((DB.templates || []).length ? ' (' + DB.templates.length + ')' : ''));
            tb.type = 'button'; tb.addEventListener('click', function () { HK.closeMenu(); templatesUI(); }); box.appendChild(tb);
          }
          csvSection(box, sec);
          if (DB.id > 0) {                                   // 2.5 (Paket 7): Aufgabenquelle (Abo je Person, Zuordnung ab Bearbeiten)
            var tsb = el('button', 'menu-item vs-tasksrc', '✓ ' + (DB.schema.tasks ? T('Aufgabenquelle …') : T('Als Aufgabenquelle verwenden …')));
            tsb.type = 'button'; tsb.addEventListener('click', function () { HK.closeMenu(); taskSourceDialog(DB.id, DB.schema, loadDb); }); box.appendChild(tsb);
          }
          if (DB.role === 'owner' && !locked() && DB.id > 0) {
            var ib = el('button', 'menu-item vs-csv vs-csv-in', '⇪ ' + T('Zeilen aus CSV hinzufügen …')); ib.type = 'button';
            ib.addEventListener('click', function () { HK.closeMenu(); HK.openImport({ targetDb: DB.id, schema: DB.schema, reload: loadDb }); });
            box.appendChild(ib);
          }
          if (OPTS.embedded && OPTS.setHead && !viewsLocked()) sec(T('Ansicht'));
          if (viewsLocked()) {
            box.appendChild(el('div', 'menu-hint vs-locked', T('🔒 Diese Datenbank ist gesperrt: Spalten, Ansichten, Filter und Sortierung sind geschützt. Einträge kannst du weiter bearbeiten.')));
            var ul = el('button', 'menu-item', T('🔓 Entsperren')); ul.type = 'button';
            ul.addEventListener('click', function () { HK.closeMenu(); setLocked(false); }); box.appendChild(ul);
            return;
          }
          var name = el('input', 'flt-val'); name.type = 'text'; name.maxLength = 40; name.value = v.name;
          liveText(name, function (val) { if (val.trim()) { v.name = val.trim(); saveSchemaSoon(); renderDb(); } });
          row(T('Name'), name);
          row(T('Layout'), sel([['table', '▦ ' + T('Tabelle')], ['board', '▥ ' + T('Board')], ['list', '☰ ' + T('Liste')], ['gallery', '▣ ' + T('Galerie')], ['calendar', '🗓 ' + T('Kalender')], ['chart', '📊 ' + T('Diagramm##Chart')], ['timeline', '┅ ' + T('Zeitleiste')]], v.type, function (x) { v.type = x; commit(); }));
          var sels = DB.schema.props.filter(groupable).map(function (p) { return [p.id, (isFx(p) ? 'ƒ ' : '') + p.name]; });
          if (v.type === 'board') row(T('Spalten nach'), sel(sels.length ? sels : [['', T('– keine Auswahl-Eigenschaft –')]], v.group_by, function (x) { if (x) v.group_by = x; commit(); }));
          if (v.type === 'table' || v.type === 'list' || v.type === 'timeline') row(T('Gruppieren'), sel([['', T('nicht gruppieren')]].concat(sels), v.group, function (x) { if (x) v.group = x; else delete v.group; commit(); }));
          row(T('Öffnen als'), sel([['side', '◨ ' + T('Seitenansicht rechts')], ['left', '◧ ' + T('Seitenansicht links')], ['center', '▣ ' + T('Mittig')], ['page', '▭ ' + T('Ganze Seite')]], v.open || 'side',
            function (x) { if (x === 'side') delete v.open; else v.open = x; commit(); }));
          if (v.type === 'table' || v.type === 'list' || v.type === 'gallery') {           // 2686: Blaettern
            row(T('Einträge pro Seite'), sel([['', T('Alle')]].concat(PAGE_SIZES.map(function (n) { return [String(n), String(n)]; })), v.page_size ? String(v.page_size) : '',
              function (x) { if (x) v.page_size = +x; else delete v.page_size; commit(); }));
          }
          if (v.type === 'calendar') {
            var dps = DB.schema.props.filter(function (p) { return p.type === 'date' || AUTO[p.type]; }).map(function (p) { return [p.id, p.name]; });
            row(T('Datum aus'), sel(dps.length ? dps : [['', T('– keine Datumsspalte –')]], v.date_by, function (x) { if (x) v.date_by = x; commit(); }));
            row(T('Zeitraum'), sel([['', T('Monat')], ['week', T('Woche')]], v.range || '', function (x) { if (x) v.range = x; else delete v.range; commit(); }));
          }
          if (v.type === 'timeline') {                     // 2.5 (Paket 1 E4): Zeitleiste
            var tds = DB.schema.props.filter(function (p) { return p.type === 'date' || AUTO[p.type]; }).map(function (p) { return [p.id, p.name]; });
            row(T('Beginn aus'), sel(tds.length ? tds : [['', T('– keine Datumsspalte –')]], v.date_by, function (x) { if (x) v.date_by = x; if (v.end_by === x) delete v.end_by; commit(); }));
            row(T('Ende aus'), sel([['', T('– Zeitraum im Beginn –')]].concat(DB.schema.props.filter(function (p) { return p.type === 'date' && p.id !== v.date_by; }).map(function (p) { return [p.id, p.name]; })),
              v.end_by || '', function (x) { if (x) v.end_by = x; else delete v.end_by; commit(); }));
            row(T('Skala'), sel([['day', T('Tag')], ['week', T('Woche')], ['month', T('Monat')], ['quarter', T('Quartal')]], v.scale || 'week', function (x) { v.scale = x; commit(); }));
            var dps2 = DB.schema.props.filter(function (p) { return p.type === 'relation' && p.target === DB.id && p.role === 'blocked_by'; });
            if (dps2.length) row(T('Abhängigkeiten'), sel([['', T('keine Pfeile')]].concat(dps2.map(function (p) { return [p.id, '→ ' + p.name]; })),
              v.arrows === false ? '' : (v.deps || dps2[0].id), function (x) { if (x) { v.deps = x; delete v.arrows; } else { delete v.deps; v.arrows = false; } commit(); }));
          }
          var stp = (v.type === 'board' ? propById(v.group_by) : (v.type === 'table' || v.type === 'list') ? propById(v.group) : null);
          if (isStatus(stp)) {                             // 2.5: Spalten/Gruppen nach Status-Gruppe statt je Option
            var gsl = el('label', 'vs-row vs-check'), gsc = el('input'); gsc.type = 'checkbox'; gsc.checked = !!v.group_status;
            gsc.addEventListener('change', function () { if (gsc.checked) v.group_status = true; else delete v.group_status; commit(); });
            gsl.appendChild(gsc); gsl.appendChild(el('span', 'vs-lbl', T('Nach Status-Gruppe (Zu erledigen / In Arbeit / Erledigt)'))); box.appendChild(gsl);
          }
          if (v.type === 'table') {                        // 2.5: Zeilenumbruch und fixierte Spalten
            var wl = el('label', 'vs-row vs-check'), wc = el('input'); wc.type = 'checkbox'; wc.checked = !!v.wrap;
            wc.addEventListener('change', function () { if (wc.checked) v.wrap = true; else delete v.wrap; commit(); });
            wl.appendChild(wc); wl.appendChild(el('span', 'vs-lbl', T('Zeilenumbruch in allen Spalten'))); box.appendChild(wl);
            row(T('Spalten fixieren'), sel([['', T('keine')], ['1', T('Name')], ['2', T('Name + 1 Spalte')], ['3', T('Name + 2 Spalten')]], v.freeze ? String(v.freeze) : '',
              function (x) { if (x) v.freeze = +x; else delete v.freeze; commit(); }));
          }
          var parRel = DB.schema.props.find(function (p) { return p.type === 'relation' && p.role === 'parent' && p.target === DB.id; });
          if (parRel && (v.type === 'table' || v.type === 'list')) {
            row(T('Unteraufgaben'), sel([['', T('flach')], ['nested', T('verschachtelt')], ['parents_only', T('nur oberste Ebene')]], v.sub ? v.sub.mode : '',
              function (x) { if (x) v.sub = { parent: parRel.id, mode: x }; else delete v.sub; commit(); }));
          }
          if (DB.role === 'owner' && !locked() && DB.id > 0) {    // 2.5: Unteraufgaben/Abhaengigkeiten aktivieren (Server legt beide Spalten an)
            [['parent', T('Unteraufgaben aktivieren'), T('Übergeordnet'), '⤷'], ['blocked_by', T('Abhängigkeiten aktivieren'), T('Blockiert durch'), '⛔']].forEach(function (x) {
              if (DB.schema.props.some(function (p) { return p.type === 'relation' && p.target === DB.id && p.role === x[0]; })) return;
              var ab = el('button', 'menu-item vs-sub', x[3] + ' ' + x[1]); ab.type = 'button';
              ab.addEventListener('click', function () {
                HK.closeMenu();
                DB.schema.props.push({ id: rid(), name: x[2], type: 'relation', target: DB.id, two_way: true, role: x[0] });
                saveSchema().then(loadDb).then(function () {
                  var pr = DB.schema.props.find(function (p) { return p.role === 'parent' && p.target === DB.id; });
                  if (x[0] === 'parent' && pr) { var cv = curView(); if (cv.type === 'table' || cv.type === 'list') { cv.sub = { parent: pr.id, mode: 'nested' }; saveSchema().then(renderDb); } }
                });
              });
              box.appendChild(ab);
            });
          }
          if (v.type === 'gallery') row(T('Kartengröße'), sel([['s', T('Klein')], ['', T('Mittel')], ['l', T('Groß')]], v.card || '', function (x) { if (x) v.card = x; else delete v.card; commit(); }));
          sec(T('Eigenschaften (anzeigen · Reihenfolge dieser Ansicht)'));
          var op = orderedProps(v);
          op.forEach(function (p, i) {
            var l = el('div', 'vs-prop'), cb = el('input'); cb.type = 'checkbox'; cb.checked = (v.hidden || []).indexOf(p.id) < 0;
            cb.setAttribute('aria-label', T('{name} anzeigen', { name: p.name }));
            cb.addEventListener('change', function () {
              var h = (v.hidden || []).filter(function (x) { return x !== p.id; }); if (!cb.checked) h.push(p.id);
              if (h.length) v.hidden = h; else delete v.hidden; commit();
            });
            l.appendChild(cb); l.appendChild(withTypeIc('vs-pname', p, p.name));
            [['↑', -1], ['↓', 1]].forEach(function (d) {
              var b = el('button', 'vs-mv', d[0]); b.type = 'button'; b.disabled = i + d[1] < 0 || i + d[1] >= op.length;
              b.setAttribute('aria-label', d[1] < 0 ? T('{name} nach oben', { name: p.name }) : T('{name} nach unten', { name: p.name }));
              b.addEventListener('click', function () {   // nur diese Ansicht
                var a = op.map(function (x) { return x.id; }), j = i + d[1], x = a[i]; a[i] = a[j]; a[j] = x; v.order = a; commit();
              });
              l.appendChild(b);
            });
            box.appendChild(l);
          });
          sec(T('Sortierung (bis zu 3 Stufen)'));
          var ss = v.sorts || [];
          ss.forEach(function (s, i) {
            var l = el('div', 'vs-sort');
            l.appendChild(sel(propOpts(true), s.pid, function (x) { s.pid = x; commit(); }));
            l.appendChild(sel([['asc', T('aufsteigend')], ['desc', T('absteigend')]], s.dir, function (x) { s.dir = x; commit(); }));
            var x = el('button', 'flt-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Sortierstufe entfernen'));
            x.addEventListener('click', function () { ss.splice(i, 1); if (ss.length) v.sorts = ss; else delete v.sorts; commit(); });
            l.appendChild(x); box.appendChild(l);
          });
          if (ss.length < 3) {
            var add = sel([['', T('+ Sortierung hinzufügen …')]].concat(propOpts(true)), '', function (x) { if (x) { v.sorts = ss.concat([{ pid: x, dir: 'asc' }]); commit(); } });
            add.classList.add('flt-add'); box.appendChild(add);
          }
          sec(T('Bedingte Farbe (erste passende Regel)'));
          var COL = [['red', '🟥 ' + T('Rot')], ['orange', '🟧 ' + T('Orange')], ['yellow', '🟨 ' + T('Gelb')], ['green', '🟩 ' + T('Grün')], ['blue', '🟦 ' + T('Blau')],
                     ['purple', '🟪 ' + T('Lila')], ['pink', '🩷 ' + T('Rosa')], ['brown', '🟫 ' + T('Braun')], ['gray', '⬜ ' + T('Grau')]];
          var cr = v.colors || [];
          cr.forEach(function (f, i) {
            var pp = fprop(f.pid) || fprop('title'), ops = opsOf(pp), l = el('div', 'vs-rule');
            l.appendChild(sel(propOpts(true), f.pid, function (x) { f.pid = x; f.op = opsOf(fprop(x))[0][0]; f.value = ''; commit(); }));
            l.appendChild(sel(ops.map(function (o) { return [o[0], o[1]]; }), f.op, function (x) { if ((x === 'status_group') !== (f.op === 'status_group') || /days$/.test(x) !== /days$/.test(f.op) || /^on_or/.test(x) !== /^on_or/.test(f.op)) f.value = ''; f.op = x; commit(); }));
            var sv2 = !NOVALUE[f.op] && fltValInput(pp, f, function (x) { f.value = x; commit(); }, function (x) { f.value = x; saveSchemaSoon(); renderDb(); });
            if (sv2) l.appendChild(sv2);
            else if (!NOVALUE[f.op]) {
              if (pp.type === 'select' || pp.type === 'multi_select' || pp.type === 'relation') {
                var src = pp.type === 'relation' ? relRows(pp.target).map(function (x) { return [String(x.id), label(x)]; }) : (pp.options || []).map(function (o) { return [o.id, o.name]; });
                l.appendChild(sel([['', T('– wählen –')]].concat(src), f.value, function (x) { f.value = x; commit(); }));
              } else {
                var vi = el('input', 'flt-val'); vi.type = (pp.type === 'date' || AUTO[pp.type]) ? 'date' : 'text';
                if (numLike(pp)) vi.inputMode = 'decimal';
                vi.value = numLike(pp) ? HK.editNum(f.value) : f.value || ''; vi.setAttribute('aria-label', T('Wert'));
                liveText(vi, function (x) { f.value = numLike(pp) ? numStore(x) : x; saveSchemaSoon(); renderDb(); }); l.appendChild(vi);
              }
            }
            l.appendChild(sel(COL, f.color, function (x) { f.color = x; commit(); }));
            var x = el('button', 'flt-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Regel entfernen'));
            x.addEventListener('click', function () { cr.splice(i, 1); if (cr.length) v.colors = cr; else delete v.colors; commit(); });
            l.appendChild(x); box.appendChild(l);
          });
          if (cr.length < 10) {
            var ar = el('button', 'menu-item', T('+ Farbregel hinzufügen')); ar.type = 'button';
            ar.addEventListener('click', function () { v.colors = cr.concat([{ pid: 'title', op: OPS.text[0][0], value: '', color: 'red' }]); commit(); });
            box.appendChild(ar);
          }
          sec(T('Weiteres'));
          var nf = (v.filters || []).length;
          var fb = el('button', 'menu-item', T('Filter bearbeiten …') + (nf ? ' (' + nf + ')' : '')); fb.type = 'button';
          fb.addEventListener('click', function () { HK.closeMenu(); var c = BOX.querySelector('.db-filter'); setTimeout(function () { filterMenu(c || anchor); }, 0); });
          box.appendChild(fb);
          var cl = el('button', 'menu-item', T('🔗 Link zur Datenbank kopieren')); cl.type = 'button';
          cl.addEventListener('click', function () {
            var u = location.origin + '/notes#' + DB.id; HK.closeMenu();
            (navigator.clipboard ? navigator.clipboard.writeText(u) : Promise.reject(new Error('x'))).then(function () { HK.toast(T('Link kopiert')); }, function () { HK.toast(u); });
          });
          box.appendChild(cl);
          var lb = el('button', 'menu-item', locked() ? T('🔓 Datenbank entsperren') : T('🔒 Datenbank sperren')); lb.type = 'button';
          lb.addEventListener('click', function () { HK.closeMenu(); setLocked(!locked()); });
          if (DB.role === 'owner') box.appendChild(lb);                    // Sperre: nur der Eigentuemer (wie bei Seiten)
          if (DB.localViews) box.appendChild(el('div', 'menu-hint', T('Diese Ansichten gehören nur zu diesem Block – die Datenbank selbst hat eigene.')));
          if (OPTS.embedded) {
            var src = el('button', 'menu-item', T('↗ Quelle öffnen: {name}', { name: label(byId(DB.id) || {}) })); src.type = 'button';
            src.addEventListener('click', function () { HK.closeMenu(); openPage(DB.id); }); box.appendChild(src);
          }
        }
        draw(); m.appendChild(box);
      });
    }
    function saveSchemaSoon() { clearTimeout(saveT); saveT = setTimeout(function () { saveSchema(); }, 400); }
    function setSort(pid, dir) { var v = curView(); if (pid) v.sorts = [{ pid: pid, dir: dir }]; else delete v.sorts; saveSchema().then(renderDb); }

    function matchFilter(r, f) {
      var p = fprop(f.pid); if (!p) return true;
      var v = f.pid === 'title' ? r.title : propValue(p, r);
      if (AUTO[p.type] && v) v = isoDay(v);
      var empty = v == null || v === '' || v === false || (Array.isArray(v) && !v.length);
      if (f.op === 'is_empty') return empty;
      if (f.op === 'not_empty') return !empty;
      if (f.op === 'checked') return !!v;
      if (f.op === 'unchecked') return !v;
      if (f.op === 'me') { var me = meRef(); return Array.isArray(v) && me != null && v.indexOf(me) >= 0; }   // 2.5: Personen
      if (relOp(f.op)) return !empty && relDate(f.op, v);
      var fv = f.value; if (fv === '' || fv == null) return true;        // unvollstaendiger Filter zaehlt nicht
      if (p.type === 'relation') fv = +fv;                                // Relation: Eintrags-IDs sind Zahlen
      if (f.op === 'next_days' || f.op === 'past_days' || f.op === 'on_or_before' || f.op === 'on_or_after') {
        if (relIncomplete(f.op, fv)) return true;                         // unvollstaendiger Wert: zaehlt nicht (auch leere Zeilen)
        return !empty && relDate(f.op, v, fv);
      }
      if (f.op === 'status_group') {                                      // 2.5: Status-Gruppe; "open" = nicht erledigt
        if (typeof fv !== 'string' || ['todo', 'doing', 'done', 'open'].indexOf(fv) < 0) return true;
        if (empty) return false;
        var grp = statusGroup(p, v);
        return grp !== null && (fv === 'open' ? grp !== 'done' : grp === fv);
      }
      if (p.type === 'date' && (f.op === 'eq' || f.op === 'before' || f.op === 'after')) {
        var dsp = dateParts(v);                                           // Datum mit Uhrzeit/Zeitraum: nach Tag (Ortszeit)
        if (dsp) {
          if (typeof fv !== 'string') return false;
          var d0 = dayIso(dsp[0]), d1 = dayIso(dsp[1]);
          return f.op === 'eq' ? d0 <= fv && fv <= d1 : f.op === 'before' ? d0 < fv : d1 > fv;
        }
      }
      if ((f.op === 'contains' || f.op === 'not_contains') && p.type === 'relation' && !Array.isArray(v)) v = [];   // ohne Verknuepfung = leere Liste (sonst fv.toLowerCase auf einer Zahl; wie saga/dbquery.py)
      switch (f.op) {
        case 'contains': return Array.isArray(v) ? v.indexOf(fv) >= 0 : String(v || '').toLowerCase().indexOf(fv.toLowerCase()) >= 0;
        case 'not_contains': return Array.isArray(v) ? (v || []).indexOf(fv) < 0 : String(v || '').toLowerCase().indexOf(fv.toLowerCase()) < 0;
        case 'is': return v === fv;
        case 'is_not': return v !== fv;
        case 'eq': return numLike(p) ? v != null && Number(v) === Number(fv) : v === fv;
        case 'gt': return v != null && Number(v) > Number(fv);
        case 'lt': return v != null && Number(v) < Number(fv);
        case 'before': return !!v && v < fv;
        case 'after': return !!v && v > fv;
      }
      return true;
    }
    function rowText(r) {
      var parts = [r.title || ''];
      DB.schema.props.forEach(function (p) {
        var v = r.props[p.id]; if (v == null) return;
        if (p.type === 'relation') (v || []).forEach(function (id) { var x = byId(id); if (x) parts.push(label(x)); });
        else if (p.type === 'person') (Array.isArray(v) ? v : []).forEach(function (r) { parts.push(personName(r)); });
        else if (p.type === 'files') (Array.isArray(v) ? v : []).forEach(function (f) { if (f && typeof f.name === 'string') parts.push(f.name); });
        else if (p.type === 'select' || p.type === 'multi_select') (Array.isArray(v) ? v : [v]).forEach(function (id) { var o = (p.options || []).find(function (x) { return x.id === id; }); if (o) parts.push(o.name); });
        else parts.push(String(v));
      });
      return parts.join(' ').toLowerCase();
    }
    function filterRows(rows) {
      var fl = curView().filters || [], q = (DB.q || '').trim().toLowerCase();
      return rows.filter(function (r) { return fl.every(function (f) { return matchFilter(r, f); }) && (!q || rowText(r).indexOf(q) >= 0); });
    }

    function filterMenu(anchor) {
      var v = curView();
      HK.openMenu(anchor, function (m) {
        var box = el('div', 'flt-box'); m.appendChild(box);      // eigener Container: das Menue-Element ist geteilt
        function commit() { saveSchemaSoon(); renderDb(); draw(); }
        function draw() {
          box.textContent = ''; box.appendChild(HK.menuLabel(T('Filter (alle müssen zutreffen)')));
          (v.filters || []).forEach(function (f, i) {
            var p = fprop(f.pid); if (!p) return;
            var line = el('div', 'flt'); line.appendChild(el('span', 'flt-name', p.name));
            var op = el('select', 'flt-op'); op.setAttribute('aria-label', T('Bedingung'));
            opsOf(p).forEach(function (o) { var opt = el('option', null, o[1]); opt.value = o[0]; op.appendChild(opt); });
            op.value = f.op; op.addEventListener('change', function () {
              var kind = function (o) { return o === 'status_group' ? 's' : (o === 'next_days' || o === 'past_days') ? 'n' : (o === 'on_or_before' || o === 'on_or_after') ? 'r' : ''; };
              if (kind(op.value) !== kind(f.op)) f.value = '';
              f.op = op.value; commit();
            });
            line.appendChild(op);
            if (NOVALUE[f.op]) op.classList.add('flt-wide');
            var sv = !NOVALUE[f.op] && fltValInput(p, f, function (x) { f.value = x; commit(); }, function (x) { f.value = x; saveSchemaSoon(); renderDb(); });
            if (sv) { sv.setAttribute('aria-label', T('Wert')); line.appendChild(sv); }
            else if (!NOVALUE[f.op]) {
              var val;
              if (p.type === 'select' || p.type === 'multi_select' || p.type === 'relation' || p.type === 'person') {
                val = el('select', 'flt-val'); var e0 = el('option', null, T('– wählen –')); e0.value = ''; val.appendChild(e0);
                (p.type === 'relation' ? relRows(p.target).map(function (x) { return { id: x.id, name: label(x) }; })
                  : p.type === 'person' ? Object.keys(PEOPLE).filter(function (k) { return !PEOPLE[k].gone; }).map(function (k) { return { id: k, name: PEOPLE[k].name }; })
                  : (p.options || []))
                  .forEach(function (o) { var opt = el('option', null, o.name); opt.value = o.id; val.appendChild(opt); });
                if (p.type === 'person' && f.value && !PEOPLE[f.value]) { var ox = el('option', null, T('Unbekannte Person')); ox.value = f.value; val.appendChild(ox); }
              } else {
                val = el('input', 'flt-val'); val.type = (p.type === 'date' || AUTO[p.type] || (isFx(p) && p.rtype === 'date')) ? 'date' : 'text';
                if (numLike(p)) val.inputMode = 'decimal';
              }
              val.value = val.tagName !== 'SELECT' && numLike(p) ? HK.editNum(f.value) : f.value || ''; val.setAttribute('aria-label', T('Wert'));
              if (val.tagName === 'SELECT') val.addEventListener('change', function () { f.value = val.value; commit(); });
              else liveText(val, function (x) { f.value = numLike(p) ? numStore(x) : x; saveSchemaSoon(); renderDb(); });
              line.appendChild(val);
            }
            var x = el('button', 'flt-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Filter entfernen'));
            x.addEventListener('click', function () { v.filters.splice(i, 1); if (!v.filters.length) delete v.filters; commit(); });
            line.appendChild(x); box.appendChild(line);
          });
          var add = el('select', 'flt-add'); add.setAttribute('aria-label', T('Filter hinzufügen'));
          var a0 = el('option', null, T('+ Filter hinzufügen …')); a0.value = ''; add.appendChild(a0);
          [fprop('title')].concat(DB.schema.props).forEach(function (p) { var o = el('option', null, p.name); o.value = p.id; add.appendChild(o); });
          add.addEventListener('change', function () {
            var p = fprop(add.value); if (!p) return;
            v.filters = (v.filters || []).concat([{ pid: p.id, op: opsOf(p)[0][0], value: '' }]); commit();
          });
          box.appendChild(add);
        }
        draw();
      });
    }

    // CSV-Export (2.5, Paket 2): diese Ansicht (Filter, Sortierung, Suche, sichtbare Spalten) oder alles; Excel (Deutsch)
    function csvUrl(all) {
      var v = curView(), q = [], excel = HK.store('hk-csv-excel') === '1', tz = '';
      try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
      if (all) q.push('all=1');
      else {
        if (DB.localViews) {                  // Block-Ansicht kennt der Server nicht: alles ausdruecklich mitschicken
          q.push('filters=' + encodeURIComponent(JSON.stringify(v.filters || [])), 'sorts=' + encodeURIComponent(JSON.stringify(v.sorts || [])));
          q.push('group=' + encodeURIComponent((v.type === 'board' ? v.group_by : v.group) || ''));
        } else q.push('view=' + encodeURIComponent(v.id));
        q.push('cols=' + encodeURIComponent(visibleProps().map(function (p) { return p.id; }).join(',')));
        if ((DB.q || '').trim()) q.push('q=' + encodeURIComponent(DB.q.trim()));
      }
      if (excel) q.push('sep=' + encodeURIComponent(';'));
      if (tz) q.push('tz=' + encodeURIComponent(tz));
      return '/api/notes/' + DB.id + '/export.csv?' + q.join('&');
    }
    function csvSection(box, sec) {
      if (DB.id < 0 && !remCap((S.shared || []).find(function (x) { return x.id === DB.id; }) || { id: DB.id }, 'csv')) return;   // anderer Server ohne csv
      sec(T('Als CSV exportieren'));
      [[false, T('Diese Ansicht (.csv)')], [true, T('Alle Einträge, alle Spalten (.csv)')]].forEach(function (x) {
        var b = el('button', 'menu-item vs-csv', '⬇ ' + x[1]); b.type = 'button';
        b.addEventListener('click', function () { HK.closeMenu(); downloadFile(csvUrl(x[0]), 'export.csv'); });
        box.appendChild(b);
      });
      var l = el('label', 'vs-row vs-check vs-csv-excel'), cb = el('input'); cb.type = 'checkbox'; cb.checked = HK.store('hk-csv-excel') === '1';
      cb.addEventListener('change', function () { HK.store('hk-csv-excel', cb.checked ? '1' : '0'); });
      l.appendChild(cb); l.appendChild(el('span', 'vs-lbl', T('Excel (Deutsch): Semikolon und Dezimalkomma'))); box.appendChild(l);
      box.appendChild(el('div', 'menu-hint', T('Ohne Seiteninhalte – dafür „Exportieren“ im Seitenmenü (Markdown).')));
    }

    function viewMenu(anchor, v) {
      HK.openMenu(anchor, function (m) {
        var name = el('input', 'menu-input'); name.type = 'text'; name.maxLength = 40; name.value = v.name; name.setAttribute('aria-label', T('Name der Ansicht'));
        liveText(name, function (val) { if (val.trim()) { v.name = val.trim(); saveSchemaSoon(); renderDb(); } }, function () { HK.closeMenu(); });
        m.appendChild(name);
        m.appendChild(HK.menuLabel(T('Darstellung')));
        m.appendChild(HK.menuItem(T('Tabelle'), function () { v.type = 'table'; saveSchema().then(renderDb); }, { ic: 'table', on: v.type === 'table' }));
        m.appendChild(HK.menuItem(T('Board'), function () { v.type = 'board'; saveSchema().then(renderDb); }, { ic: 'board', on: v.type === 'board' }));
        m.appendChild(HK.menuItem(T('Liste'), function () { v.type = 'list'; saveSchema().then(renderDb); }, { ic: 'list', on: v.type === 'list' }));
        m.appendChild(HK.menuItem(T('Galerie'), function () { v.type = 'gallery'; saveSchema().then(renderDb); }, { ic: 'gallery', on: v.type === 'gallery' }));
        m.appendChild(HK.menuItem(T('Kalender'), function () { v.type = 'calendar'; saveSchema().then(renderDb); }, { ic: 'calendar', on: v.type === 'calendar' }));
        m.appendChild(HK.menuItem(T('Diagramm##Chart'), function () { v.type = 'chart'; saveSchema().then(renderDb); }, { ic: 'chart', on: v.type === 'chart' }));
        m.appendChild(HK.menuItem(T('Zeitleiste'), function () { v.type = 'timeline'; saveSchema().then(renderDb); }, { ic: 'timeline', on: v.type === 'timeline' }));
        var sels = DB.schema.props.filter(groupable);
        if (v.type === 'board' && sels.length) {
          m.appendChild(HK.menuLabel(T('Gruppieren nach')));
          sels.forEach(function (p) { m.appendChild(HK.menuItem(p.name, function () { v.group_by = p.id; saveSchema().then(renderDb); }, { on: v.group_by === p.id })); });
        }
        if (views().length > 1) {
          m.appendChild(el('div', 'menu-sep'));
          m.appendChild(HK.menuItem(T('Ansicht löschen'), function () {
            var nv = views().filter(function (x) { return x !== v; }); if (DB.localViews) DB.localViews = nv; else DB.schema.views = nv; saveSchema().then(renderDb);
          }, { ic: 'trash', danger: true }));
        }
      });
    }
    function addView(anchor) {
      HK.openMenu(anchor, function (m) {
        m.appendChild(HK.menuLabel(T('Neue Ansicht')));
        [['table', T('Tabelle')], ['board', T('Board')], ['list', T('Liste')], ['gallery', T('Galerie')], ['calendar', T('Kalender')], ['chart', T('Diagramm##Chart')], ['timeline', T('Zeitleiste')]].forEach(function (t) {
          m.appendChild(HK.menuItem(t[1], function () {
            var v = { id: rid(), name: t[1], type: t[0] };
            var s = DB.schema.props.find(function (p) { return p.type === 'select'; }); if (t[0] === 'board' && s) v.group_by = s.id;
          var dd = DB.schema.props.find(function (p) { return p.type === 'date'; }); if ((t[0] === 'calendar' || t[0] === 'timeline') && dd) v.date_by = dd.id;
            if (t[0] === 'timeline') v.scale = 'week';
            views().push(v); setViewId(v.id); saveSchema().then(renderDb);
          }, { ic: VIEW_ICON[t[0]] }));
        });
      });
    }

    function viewBar() {
      var bar = el('div', 'db-bar'), tabs = el('div', 'db-tabs'), cur = curView();
      tabs.setAttribute('role', 'group'); tabs.setAttribute('aria-label', T('Ansichten'));
      views().forEach(function (v) {
        var b = el('button', 'db-tab' + (v === cur ? ' on' : '')); b.type = 'button';
        b.appendChild(HK.iconBox('i:' + (VIEW_ICON[v.type] || 'table'), 'db-tab-ic', 14)); b.appendChild(el('span', 'db-tab-t', v.name));   // AE-31
        b.title = v === cur ? T('Ansicht bearbeiten') : T('Ansicht wechseln');
        b.setAttribute('aria-pressed', v === cur ? 'true' : 'false');      // A11Y-20: aktive Ansicht nicht nur ueber .on
        b.addEventListener('click', function () { if (v === cur) { if (viewsLocked()) lockedHint(); else viewMenu(b, v); } else { setViewId(v.id); renderDb(); } });
        tabs.appendChild(b);
      });
      var pl = el('button', 'db-tab db-tab-add', '+'); pl.type = 'button'; pl.title = T('Ansicht hinzufügen'); pl.setAttribute('aria-label', T('Ansicht hinzufügen'));
      pl.addEventListener('click', function () { addView(pl); }); if (!viewsLocked() && !ro()) tabs.appendChild(pl);   // Lesen/Kommentieren: wuerde nicht gespeichert (BUG-093)
      if (headOn('tabs')) bar.appendChild(tabs);
      var shown = filterRows(DB.rows).length;
      bar.appendChild(el('span', 'db-count', shown !== DB.rows.length ? T('{n} von {total} Einträgen', { n: shown, total: DB.rows.length }) : DB.rows.length === 1 ? T('1 Eintrag') : T('{n} Einträge', { n: shown })));
      var nf = (cur.filters || []).length;
      var fb = el('button', 'db-chip db-filter' + (nf ? ' on' : ''), nf ? T('Filter') + ' · ' + nf : T('Filter')); fb.type = 'button';
      fb.addEventListener('click', function () { if (viewsLocked()) lockedHint(); else filterMenu(fb); }); bar.appendChild(fb);
      var ss = cur.sorts || [];
      if (ss.length) {
        var sp = fprop(ss[0].pid);
        var sb = el('button', 'db-chip on', T('Sortiert:') + ' ' + (sp ? sp.name : '?') + (ss[0].dir === 'desc' ? ' ↓' : ' ↑') + (ss.length > 1 ? ' +' + (ss.length - 1) : '') + '  ×'); sb.type = 'button';
        sb.title = T('Sortierung aufheben'); sb.addEventListener('click', function () { if (viewsLocked()) lockedHint(); else setSort(null); }); bar.appendChild(sb);
      }
      var q = el('input', 'db-search'); q.type = 'search'; q.placeholder = T('🔍 Suchen'); q.value = DB.q || ''; q.setAttribute('aria-label', T('In der Datenbank suchen'));
      q.addEventListener('input', function () {
        DB.q = q.value; clearTimeout(searchT);
        searchT = setTimeout(function () { renderDb(); var n = BOX.querySelector('.db-search'); if (n) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }, 200);
      });
      bar.appendChild(q);
      if (locked()) {
        var lk = el('button', 'db-chip db-lock', T('🔒 Gesperrt')); lk.type = 'button'; lk.title = T('Gesperrt – klicken zum Entsperren');
        if (DB.role === 'owner') lk.addEventListener('click', function () { setLocked(false); }); else lk.title = T('Der Eigentümer hat die Datenbank gesperrt');
        bar.appendChild(lk);
      }
      if (ro()) { var rc = el('span', 'db-chip db-ro-chip', T('👁 Nur lesen')); bar.appendChild(rc); }
      var gb = el('button', 'db-chip db-gear', T('⚙ Ansicht')); gb.type = 'button'; gb.title = T('Ansicht-Einstellungen');
      gb.addEventListener('click', function () { viewSettings(gb); }); bar.appendChild(gb);
      var nb = el('button', 'btn db-new-top', T('+ Neu')); nb.type = 'button'; if (!ro()) bar.appendChild(nb);
      nb.addEventListener('click', function () {
        if (!(DB.templates || []).length) return newRow();
        HK.openMenu(nb, function (m) {                // Notion: "Neu ▾" mit den Vorlagen dieser Datenbank
          var dt = defaultTpl();
          m.appendChild(HK.menuItem(T('Leerer Eintrag'), function () { newRow(null, true); }, { ic: 'file' }));
          m.appendChild(HK.menuLabel(T('Vorlagen')));
          DB.templates.forEach(function (t) {
            m.appendChild(HK.menuItem(t.title || T('Vorlage'), function () { newFromTemplate(t.id); }, { icon: ti(t.icon) || '📐', hint: t.id === dt ? T('Standard') : '' }));
          });
          if (DB.role === 'owner') {
            m.appendChild(el('div', 'menu-sep'));
            m.appendChild(HK.menuItem(T('Vorlagen verwalten …'), templatesUI, { ic: 'settings' }));
          }
        });
      });
      if ((DB.templates || []).length) nb.textContent = T('+ Neu') + ' ▾';
      return bar;
    }

    var dragId = null, boardLim = {}, boardKeep = null;
    // "Mehr laden" unter einer Spalte: haengt die naechsten BOARD_PAGE Karten an; hkAll (Drucken) setzt alle ein
    function boardMore(rows, list, g, ck, lim) {
      var b = el('button', 'btn board-more'); b.type = 'button'; b.style.margin = '.25rem .4rem';   // auch fuer Leser (board-add ist dort aus)
      function txt() { b.textContent = T('Mehr laden') + ' '; b.appendChild(el('span', 'board-n', T('(+{n} weitere)', { n: rows.length - lim }))); }
      function grow(to) {
        if (!list.isConnected) return;   // Board wurde neu gezeichnet: Schleife beenden
        if (list.dataset.done !== '1') { setTimeout(function () { grow(to); }, 30); return; }   // erste Haeppchen laufen noch
        var f = document.createDocumentFragment();
        rows.slice(lim, to).forEach(function (r) { f.appendChild(boardCard(r, g)); });
        list.appendChild(f); lim = boardLim[ck] = to;
        if (lim >= rows.length) b.remove(); else txt();
      }
      b.addEventListener('click', function () { grow(Math.min(rows.length, lim + BOARD_PAGE)); });
      b.hkAll = function () { grow(rows.length); };
      txt(); return b;
    }
    function boardCard(r, g) {
      var c = tint(el('div', 'board-card'), r); c.dataset.id = r.id; c.draggable = true; c.tabIndex = 0; c.setAttribute('role', 'button');
      var bt = el('div', 'board-title', (ti(r.icon) ? ti(r.icon) + ' ' : '') + (r.title || T('Unbenannt')));
      if (r.blocked) bt.insertBefore(blockedMark(r), bt.firstChild);
      c.appendChild(bt);
      visibleProps().forEach(function (p) {
        if (p.id === g.id) return;
        var v = r.props[p.id];
        if (isFx(p)) { var fn = fxNode(p, r); if (fn) { var fl = el('div', 'board-prop'); fl.appendChild(el('span', null, p.name + ': ')); fl.appendChild(fn); c.appendChild(fl); } return; }
        if (v == null || v === '' || v === false || (Array.isArray(v) && !v.length)) return;
        var line = el('div', 'board-prop');
        if (p.type === 'select' || p.type === 'multi_select') {
          (Array.isArray(v) ? v : [v]).forEach(function (id) { var o = (p.options || []).find(function (x) { return x.id === id; }); if (o) line.appendChild(optChip(o)); });
        } else if (p.type === 'relation') line.appendChild(relChips(v, false));
        else if (p.type === 'person') line.appendChild(personChips(v));
        else if (p.type === 'files') line.appendChild(fileChips(v, false));
        else if (p.type === 'checkbox') line.textContent = '☑ ' + p.name;
        else if (p.type === 'date') {                // Design-Runde: Linien-Symbol (Kalender) statt Zeichen
          line.classList.add('board-date'); line.appendChild(HK.iconBox('i:calendar', 'board-date-ic', 13)).setAttribute('aria-hidden', 'true');
          line.appendChild(el('span', null, dateText(v))); line.title = dateTitle(v);
        }
        else if (numLike(p)) { line.appendChild(el('span', null, p.name + ': ')); line.appendChild(numNode(p, v)); }
        else line.textContent = String(v);
        c.appendChild(line);
      });
      c.addEventListener('click', function () { openRowUI(r.id); });
      c.addEventListener('keydown', function (e) { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openRowUI(r.id); } });   // A11Y-21: auch Leertaste
      c.addEventListener('dragstart', function (e) { dragId = r.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData(ROW_DRAG, String(r.id)); c.classList.add('dragging'); });
      c.addEventListener('dragend', function () { dragId = null; c.classList.remove('dragging'); });
      return c;
    }
    function autoGroups(p) {                       // Status einschalten: Gruppen nach Name/Reihenfolge vorschlagen
      var n = (p.options || []).length;
      (p.options || []).forEach(function (o, i) {
        if (o.group) return;
        var nm = (o.name || '').toLowerCase();
        o.group = /erledigt|done|fertig|abgeschlossen|готово|hecho|เสร็จ/.test(nm) || (i === n - 1 && n > 1) ? 'done'
          : /arbeit|doing|progress|läuft|в работе|en curso|กำลัง/.test(nm) || (i > 0 && i < n - 1) ? 'doing' : 'todo';
      });
    }
    function sgFirst(g, k) { var o = (g.options || []).find(function (x) { return (x.group || 'todo') === k; }); return o ? o.id : null; }
    function renderBoard() {
      var v = curView(), g = propById(v.group_by), wrap = el('div', 'board');
      if (!groupable(g)) {
        g = DB.schema.props.find(function (p) { return p.type === 'select'; });
        if (g) { v.group_by = g.id; saveSchemaSoon(); }
      }
      if (!g) {
        wrap.appendChild(el('p', 'nt-empty', T('Für ein Board braucht die Datenbank eine Auswahl-Eigenschaft (z. B. Status).')));
        var mk = el('button', 'btn', T('Status-Spalte anlegen')); mk.type = 'button';
        mk.addEventListener('click', function () {
          var p = { id: rid(), name: T('Status'), type: 'select', options: [{ id: rid(), name: T('Offen'), color: 'gray' }, { id: rid(), name: T('In Arbeit'), color: 'blue' }, { id: rid(), name: T('Erledigt'), color: 'green' }] };
          DB.schema.props.push(p); v.group_by = p.id; saveSchema().then(renderDb);
        });
        wrap.appendChild(mk); return wrap;
      }
      var rows = sortedRows(), fxg = g.type !== 'select';    // nach Formel: Spalten = vorkommende Werte, nur lesend
      var cols = groupCols(rows, g, v.group_status);
      if (!cols[0].rows.length) cols.shift();           // "Ohne Status" nur, wenn es solche Zeilen gibt
      cols.forEach(function (col, colIdx) {
        var c = el('div', 'board-col'), h = el('div', 'board-head');
        h.appendChild(col.o ? groupChip(col.o, g) : el('span', 'board-none', T('Ohne {name}', { name: g.name }))); h.appendChild(el('span', 'board-n', String(col.rows.length)));
        c.appendChild(h); c.setAttribute('role', 'group'); c.setAttribute('aria-label', (h.textContent || '').replace(/\s+/g, ' ').trim());   // A11Y-21
        // Bughunt P07: je Spalte zuerst BOARD_PAGE Karten, der Rest per "Mehr laden" (1500 Karten = ~50 000 Knoten).
        // Aufgeklappt bleibt aufgeklappt (auch nach renderDb); eine gerade gezogene oder neue Karte ist immer zu sehen.
        var ck = curView().id + ':' + (col.o ? col.o.id : ''), lim = Math.max(BOARD_PAGE, boardLim[ck] || 0);
        col.rows.forEach(function (r, i) { if ((r.id === boardKeep || FRESH[r.id]) && i >= lim) lim = i + 1; });
        lim = boardLim[ck] = Math.min(lim, col.rows.length);
        var list = el('div', 'board-cards'); chunked(col.rows.slice(0, lim), function (r) { return boardCard(r, g); }, list, null, colIdx < BOARD_SYNC_COLS ? BOARD_FIRST : 0); c.appendChild(list);
        if (lim < col.rows.length) c.appendChild(boardMore(col.rows, list, g, ck, lim));
        var add = el('button', 'board-add', T('+ Neu')); add.type = 'button';
        add.addEventListener('click', function () { var pr = {}; if (col.o && !fxg) pr[g.id] = col.o.sg ? sgFirst(g, col.o.id) : col.o.id; newRow(pr); });
        c.appendChild(add);
        if (fxg) { c.title = T('Nach Formel gruppiert – Karten lassen sich nicht zwischen Spalten ziehen.'); wrap.appendChild(c); return; }
        c.addEventListener('dragover', function (e) { if (dragId) { e.preventDefault(); c.classList.add('over'); } });
        c.addEventListener('dragleave', function (e) { if (!c.contains(e.relatedTarget)) c.classList.remove('over'); });
        c.addEventListener('drop', c.hkDrop = function (e) {
          e.preventDefault(); c.classList.remove('over');
          var r = DB.rows.find(function (x) { return x.id === dragId; }); dragId = null; if (!r) return;
          var nv = col.o ? (col.o.sg ? sgFirst(g, col.o.id) : col.o.id) : null;
          if (col.o && col.o.sg && statusGroup(g, r.props[g.id]) === col.o.id) return;      // schon in dieser Gruppe
          if ((r.props[g.id] || null) === nv) return;
          boardKeep = r.id;                            // in der Zielspalte sichtbar, auch hinter "Mehr laden"
          setProp(r, g.id, nv).then(renderDb);
        });
        wrap.appendChild(c);
      });
      scrollHints(wrap);                               // Bughunt D15: Schatten am Rand, wenn es seitlich weitergeht
      return wrap;
    }



    // Kompakte Anzeige eines Werts (Liste, Galerie)
    function valueDisplay(p, r) {
      if (isFx(p)) { var fn = fxNode(p, r); if (!fn) return null; var fs = el('span', 'dv dv-' + p.type); fs.appendChild(fn); return fs; }
      var v = propValue(p, r);
      if (v == null || v === '' || v === false || (Array.isArray(v) && !v.length)) return null;
      var s = el('span', 'dv dv-' + p.type);
      if (p.type === 'relation') { var rc = relChips(v, true); return rc.childNodes.length ? rc : null; }
      if (p.type === 'person') return Array.isArray(v) && v.length ? personChips(v) : null;
      if (p.type === 'files') return Array.isArray(v) && v.length ? fileChips(v, true) : null;
      if (p.type === 'select' || p.type === 'multi_select') {
        (Array.isArray(v) ? v : [v]).forEach(function (id) { var o = (p.options || []).find(function (x) { return x.id === id; }); if (o) s.appendChild(optChip(o)); });
        return s.childNodes.length ? s : null;
      }
      if (p.type === 'checkbox') s.textContent = '☑ ' + p.name;
      else if (p.type === 'date') { s.textContent = dateText(v); s.title = dateTitle(v); }
      else if (p.type === 'url') s.textContent = String(v).replace(/^https?:\/\//, '');
      else if (AUTO[p.type]) s.textContent = stampText(v);
      else if (numLike(p)) s.appendChild(numNode(p, v));
      else s.textContent = String(v);
      return s;
    }
    // Zeile oeffnen wie in der Ansicht eingestellt: Seitenansicht (rechts), mittig oder ganze Seite
    function openRowUI(id) {
      var mode = curView().open || 'side';
      if (mode === 'page') return openPage(id);
      return openPeek(id, { mode: mode, dbId: DB.id, schema: DB.schema, ids: sortedRows().map(function (x) { return x.id; }),
        refresh: function () { return loadDb(); }, setMode: function (m) { curView().open = m; saveSchemaSoon(); } });
    }
    function openRow(r) { return function () { openRowUI(r.id); }; }
    function renderList() {
      var wrap = el('div', 'dbl'), items = [], all = [], vp = visibleProps();
      eachGrouped(sortedRows(), function (o, n, g) { all.push({ o: o, n: n, g: g }); }, function (r) { all.push({ r: r }); });
      items = pageItems(all);
      function mk(i) {
        var it = items[i], r = it.r;
        if (!r) {
          var h = el('div', 'dbl-group'); h.appendChild(it.o ? groupChip(it.o, it.g) : el('span', 'board-none', T('Ohne {name}', { name: it.g.name }))); h.appendChild(el('span', 'board-n', String(it.n)));
          return h;
        }
        var line = tint(el('div', 'dbl-row'), r); line.dataset.id = r.id; line.tabIndex = 0; line.setAttribute('role', 'button');
        var left = el('div', 'dbl-left'), lv = curView();
        if (lv.sub && lv.sub.mode === 'nested' && !lv.group) { left.appendChild(subToggle(r)); if (!r._match) line.classList.add('db-row-ctx'); }
        if (r.blocked) left.appendChild(blockedMark(r));
        left.appendChild(icoNode(r.icon, '📄', 'dbl-ic')); left.appendChild(el('span', 'dbl-title', r.title || T('Unbenannt')));
        var right = el('div', 'dbl-props');
        vp.forEach(function (p) { var n = valueDisplay(p, r); if (n) right.appendChild(n); });
        line.appendChild(left); line.appendChild(right);
        line.addEventListener('click', openRow(r)); line.addEventListener('keydown', function (e) { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openRowUI(r.id); } });   // A11Y-21: auch Leertaste
        return line;
      }
      var nb = el('button', 'db-new-row', T('+ Neu')); nb.type = 'button'; nb.addEventListener('click', function () { newRow(); });
      if (items.length >= VLIST_MIN) {               // lange Liste: nur der Ausschnitt (wie die Tabelle)
        var tv = curView(), V = vlist(wrap, items.length, mk, function (i) { var it = items[i]; return 'l:' + tv.id + ':' + (it.r ? it.r.id : 'g:' + (it.o ? it.o.id : '')); },
          function (px) { var p = el('div', 'dbl-vpad'); p.style.height = px + 'px'; p.style.flex = 'none'; p.setAttribute('aria-hidden', 'true'); return p; },
          nb, DB.vh || (DB.vh = new Map()), null);
        wrap.appendChild(nb);
        wrap.vlist = V;                              // renderDb setzt den Ausschnitt nach dem Einhaengen ein
      } else items.forEach(function (it, i) { wrap.appendChild(mk(i)); });
      if (!nb.parentNode) wrap.appendChild(nb);
      wrap.dataset.rows = String(items.filter(function (it) { return it.r; }).length);
      return wrap;
    }
    function renderGallery() {
      var g = el('div', 'dbg' + (curView().card ? ' dbg-' + curView().card : ''));
      var nb = el('button', 'dbg-new', T('+ Neu')); nb.type = 'button'; nb.addEventListener('click', function () { newRow(); }); g.appendChild(nb);
      var grows = sortedRows(), gpr = paging(grows.map(function (r) { return r.id; }));
      if (gpr) grows = grows.slice(gpr.a, gpr.b);
      chunked(grows, function (r) {
        var c = tint(el('div', 'dbg-card'), r); c.dataset.id = r.id; c.tabIndex = 0; c.setAttribute('role', 'button');
        var pv = el('div', 'dbg-prev');
        if (r.preview) { var im = el('img'); im.loading = 'lazy'; im.decoding = 'async'; im.src = thumb(r.preview, 640); im.alt = ''; pv.appendChild(im); }
        else pv.appendChild(icoNode(r.icon, '📄', 'dbg-ph'));
        c.appendChild(pv);
        var body = el('div', 'dbg-body'), tl = el('div', 'dbg-title');
        if (r.icon) tl.appendChild(icoNode(r.icon, '', 'dbg-tic'));
        tl.appendChild(document.createTextNode(r.title || T('Unbenannt'))); body.appendChild(tl);
        visibleProps().forEach(function (p) { var n = valueDisplay(p, r); if (n) body.appendChild(n); });
        c.appendChild(body);
        c.addEventListener('click', openRow(r)); c.addEventListener('keydown', function (e) { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openRowUI(r.id); } });   // A11Y-21: auch Leertaste
        return c;
      }, g, nb, 120);
      return g;
    }
    // Viele Karten (Galerie, Board): die ersten sofort, den Rest in kurzen Haeppchen danach (Seite bleibt bedienbar) -
    // am Ende steht genau derselbe DOM wie frueher. Neu gerendert (renderDb) -> laufende Haeppchen hoeren auf.
    // Karten entstehen in Haeppchen von ~12 ms, eingehaengt werden sie erst, wenn sich die Anzahl im DOM verdoppelt
    // (bzw. am Ende): jedes Einhaengen kostet ein Layout des ganzen Boards - so bleibt es bei wenigen Layouts.
    var renderGen = 0;
    function chunked(list, make, parent, before, first) {
      var gen = renderGen, i = Math.min(list.length, first), shown = i, frag = document.createDocumentFragment(), held = 0;
      for (var k = 0; k < i; k++) parent.insertBefore(make(list[k]), before);
      function step(all) {
        if (gen !== renderGen) return;
        var t0 = Date.now();
        while (i < list.length && (all === true || Date.now() - t0 < 12)) { frag.appendChild(make(list[i++])); held++; }
        if (i >= list.length || held >= shown) { parent.insertBefore(frag, before); shown += held; held = 0; }
        if (i < list.length) setTimeout(step, 0); else parent.dataset.done = '1';
      }
      parent.hkFlush = function () { if (parent.dataset.done !== '1') step(true); };   // Drucken: sofort alles einsetzen
      if (i < list.length) setTimeout(step, 0); else parent.dataset.done = '1';
    }
    // Kopf einer eingebetteten Datenbank: Titel fuehrt zur vollen Datenbank-Seite
    // Kalender: Monatsraster, Eintraege am Tag ihres Datums, Ziehen aendert das Datum
    var fMonth = new Intl.DateTimeFormat(window.SAGA_LOCALE, { month: 'long', year: 'numeric' }), calDrag = null;
    // 2.5 Paket 4: Ansicht "Diagramm" - der Server rechnet (GET /api/notes/{db}/chart, dieselbe Logik wie das Widget),
    // Filter der Ansicht wirken davor. Klick auf Balken/Segment: diese Eintraege als Liste darunter.
    function renderChart() {
      var v = curView(), wrap = el('div', 'dbc'), bar = el('div', 'dbc-bar'), out = el('div', 'dbc-out'), rowsBox = el('div', 'dbc-rows');
      if (!v.chart) v.chart = { type: 'bar', x: '', agg: 'count' };
      var spec = v.chart;
      if (!spec.x && spec.type !== 'number') {                // Vorschlag: erste Auswahl (sonst Datum, sonst Name)
        var sp = DB.schema.props.find(function (p) { return p.type === 'select'; }) || DB.schema.props.find(chartIsDate);
        spec.x = sp ? sp.id : 'title'; if (sp && sp.status) spec.status = true; saveSchemaSoon();
      }
      wrap.appendChild(bar); wrap.appendChild(out); wrap.appendChild(rowsBox);
      if (!ro() && !viewsLocked()) {
        var eb = el('button', 'btn btn-sm', '⚙ ' + T('Diagramm einrichten')); eb.type = 'button';
        eb.addEventListener('click', function () { chartSettings(eb, spec); }); bar.appendChild(eb);
      }
      out.appendChild(el('div', 'wg-note', '…'));
      var tz = ''; try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
      // Spec und Filter immer aus dem Browser-Stand (gerade geaendert und noch nicht gespeichert, Block-Ansichten, Lesen)
      var q = '?ids=1' + (tz ? '&tz=' + encodeURIComponent(tz) : '') + '&view=' + encodeURIComponent(v.id || '')
        + '&chart=' + encodeURIComponent(JSON.stringify(spec)) + '&filters=' + encodeURIComponent(JSON.stringify(v.filters || []));
      var gen = renderGen;
      api('GET', '/api/notes/' + DB.id + '/chart' + q).then(function (r) {
        if (gen !== renderGen) return;
        out.textContent = '';
        if (!r || r.error || !r.chart) {
          out.appendChild(el('div', 'wg-note', r && r.error === 'unsupported' ? T('Diagramm nur auf dem Ursprungsserver') : WG_ERR[(r && r.error) || 'bad_cfg'] || WG_ERR.bad_cfg)); return;
        }
        var res = r.chart;
        out.appendChild(chartSvg(res, { title: v.name, ctx: chartCtx(spec, res, DB.schema.props), cap: chartAggLabel(spec), onCat: res.ids ? function (i) {
          rowsBox.textContent = '';
          var ids = res.ids[i] || [], c = res.cats[i] || {}, head = el('div', 'dbc-rows-h');
          head.appendChild(el('strong', null, chartCatLabel(res, c) + ' · ' + T('{n} {n:Eintrag|Einträge}', { n: ids.length })));
          var x = el('button', 'btn-icon', '✕'); x.type = 'button'; x.setAttribute('aria-label', T('Schließen'));
          x.addEventListener('click', function () { rowsBox.textContent = ''; }); head.appendChild(x); rowsBox.appendChild(head);
          var byRow = {}; DB.rows.forEach(function (rr) { byRow[rr.id] = rr; });
          var ul = el('ul', 'dbc-list');
          ids.slice(0, 200).forEach(function (id) {
            var rr = byRow[id]; if (!rr) return;
            var li = el('li'), a = el('button', 'linkish', (rr.icon && !/^\//.test(rr.icon) ? rr.icon + ' ' : '') + (rr.title || T('Unbenannt'))); a.type = 'button';
            a.addEventListener('click', function () { openRowUI(id); }); li.appendChild(a); ul.appendChild(li);
          });
          rowsBox.appendChild(ul);
        } : null }));
      }).catch(function (err) {
        if (gen !== renderGen) return;
        out.textContent = '';
        out.appendChild(el('div', 'wg-note', err && err.status === 404 && !remoteId(DB.id) ? T('Diagramme gibt es erst mit einer neueren Server-Version') : T('Diagramm nicht geladen: {err}', { err: err.message })));
      });
      return wrap;
    }
    function chartSettings(anchor, spec) {
      HK.openMenu(anchor, function (m) {
        var box = el('div', 'flt-box vs');
        function draw() {
          box.textContent = '';
          function sel(lbl, opts, val, fn) {
            var l = el('label', 'vs-row'), s = el('select', 'flt-val'); l.appendChild(el('span', 'vs-lbl', lbl));
            opts.forEach(function (o) { var e = el('option', null, o[1]); e.value = o[0]; s.appendChild(e); });
            s.value = val == null ? '' : String(val); s.addEventListener('change', function () { fn(s.value); }); l.appendChild(s); box.appendChild(l);
          }
          function row(lbl, type, val, fn, attrs) {
            var l = el('label', 'vs-row' + (type === 'checkbox' ? ' vs-check' : '')), i = el('input', type === 'checkbox' ? null : 'flt-val'); i.type = type;
            Object.keys(attrs || {}).forEach(function (k) { i.setAttribute(k, attrs[k]); });
            if (type === 'checkbox') { i.checked = !!val; l.appendChild(i); l.appendChild(el('span', 'vs-lbl', lbl)); }
            else { i.value = val == null ? '' : String(val); l.appendChild(el('span', 'vs-lbl', lbl)); l.appendChild(i); }
            i.addEventListener('change', function () { fn(type === 'checkbox' ? i.checked : i.value); }); box.appendChild(l);
          }
          chartSpecRows(row, sel, spec, DB.schema.props, titleName(), function (redraw) { saveSchemaSoon(); renderDb(); if (redraw) draw(); });
        }
        draw(); m.appendChild(box);
      });
    }

    function renderCalendar() {
      var v = curView(), wrap = el('div', 'cal'), dp = propById(v.date_by), week = v.range === 'week';
      if (!dp || !(dp.type === 'date' || AUTO[dp.type])) {
        dp = DB.schema.props.find(function (p) { return p.type === 'date'; }) || DB.schema.props.find(function (p) { return AUTO[p.type]; });
        if (dp) { v.date_by = dp.id; saveSchemaSoon(); }
      }
      if (!dp) {
        wrap.appendChild(el('p', 'nt-empty', T('Für einen Kalender braucht die Datenbank eine Datumsspalte.')));
        var mk = el('button', 'btn', T('Datumsspalte anlegen')); mk.type = 'button';
        mk.addEventListener('click', function () { var p = { id: rid(), name: T('Datum'), type: 'date' }; DB.schema.props.push(p); v.date_by = p.id; saveSchema().then(renderDb); });
        wrap.appendChild(mk); return wrap;
      }
      var editable = dp.type === 'date', now = new Date(), today = ymd(now);
      if (!DB.calMonth) DB.calMonth = new Date(now.getFullYear(), now.getMonth(), 1);
      if (!DB.calWeek) DB.calWeek = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (now.getDay() + 6) % 7);
      var m0 = DB.calMonth, w0 = DB.calWeek;
      wrap.classList.toggle('cal-week', week);
      var head = el('div', 'cal-head');
      var navs = week ? [['‹', -7, T('Vorige Woche')], ['›', 7, T('Nächste Woche')]] : [['‹', -1, T('Voriger Monat')], ['›', 1, T('Nächster Monat')]];
      var w6 = new Date(w0.getFullYear(), w0.getMonth(), w0.getDate() + 6);
      navs.forEach(function (x, i) {
        var b = el('button', 'icon-btn cal-nav', x[0]); b.type = 'button'; b.setAttribute('aria-label', x[2]);
        b.addEventListener('click', function () {
          if (week) DB.calWeek = new Date(w0.getFullYear(), w0.getMonth(), w0.getDate() + x[1]); else DB.calMonth = new Date(m0.getFullYear(), m0.getMonth() + x[1], 1);
          renderDb();
        });
        if (i === 0) head.appendChild(b);
        else { head.appendChild(el('span', 'cal-title', week ? fDate2.format(w0) + ' – ' + fDate2.format(w6) : fMonth.format(m0))); head.appendChild(b); }
      });
      var tb = el('button', 'db-chip cal-today', T('Heute')); tb.type = 'button';
      tb.addEventListener('click', function () {
        DB.calMonth = new Date(now.getFullYear(), now.getMonth(), 1); DB.calWeek = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (now.getDay() + 6) % 7); renderDb();
      }); head.appendChild(tb);
      var seg = el('span', 'cal-seg'); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', T('Zeitraum'));
      [['', T('Monat')], ['week', T('Woche')]].forEach(function (x) {      // Woche/Monat umschalten (pro Ansicht gespeichert)
        var b = el('button', 'db-chip cal-range' + ((v.range || '') === x[0] ? ' on' : ''), x[1]); b.type = 'button'; b.dataset.range = x[0] || 'month';
        b.setAttribute('aria-pressed', (v.range || '') === x[0] ? 'true' : 'false');
        b.addEventListener('click', function () {
          if ((v.range || '') === x[0]) return;
          if (x[0]) { v.range = x[0]; var ref = DB.calMonth.getMonth() === now.getMonth() && DB.calMonth.getFullYear() === now.getFullYear() ? now : DB.calMonth; DB.calWeek = new Date(ref.getFullYear(), ref.getMonth(), ref.getDate() - (ref.getDay() + 6) % 7); }
          else { delete v.range; DB.calMonth = new Date(w0.getFullYear(), w0.getMonth(), 1); }
          if (viewsLocked() || ro()) renderDb(); else saveSchema().then(renderDb);
        });
        seg.appendChild(b);
      });
      head.appendChild(seg);
      if (window.HKCal) {                          // externe Termine (mailcow/Nextcloud) einblenden - pro Ansicht
        var xb = el('button', 'db-chip' + (v.ext ? ' on' : ''), '📅 ' + T('Termine')); xb.type = 'button';
        xb.title = v.ext ? T('Externe Termine ausblenden') : T('Termine aus verbundenen Kalendern einblenden');
        xb.addEventListener('click', function () { if (viewsLocked()) { lockedHint(); return; } if (v.ext) delete v.ext; else v.ext = true; saveSchema().then(renderDb); });
        head.appendChild(xb);
      }
      head.appendChild(el('span', 'cal-src', T('nach „{name}“', { name: dp.name })));
      wrap.appendChild(head);
      var start, ndays;
      if (week) { start = w0; ndays = 7; }
      else {
        start = new Date(m0.getFullYear(), m0.getMonth(), 1 - ((m0.getDay() + 6) % 7));
        ndays = 7 * Math.ceil((((m0.getDay() + 6) % 7) + new Date(m0.getFullYear(), m0.getMonth() + 1, 0).getDate()) / 7);
      }
      var first = ymd(start), last = ymd(new Date(start.getFullYear(), start.getMonth(), start.getDate() + ndays - 1));
      // Eintraege je Tag: Zeitraum auf jedem Tag (max. 62), Uhrzeit (Ortszeit) vor dem Namen; Sortierung nach Beginn
      var byDay = {}, noDate = 0;
      sortedRows().forEach(function (r) {
        var val = propValue(dp, r); if (!val) { noDate++; return; }
        if (AUTO[dp.type]) { (byDay[isoDay(val)] = byDay[isoDay(val)] || []).push({ r: r }); return; }
        var dps = dateParts(val), d0 = dps ? dayIso(dps[0]) : String(val).slice(0, 10), d1 = dps ? dayIso(dps[1]) : d0, hm = dps && dps[2].length > 10 ? dps[2].slice(11, 16) : '';
        if (d1 < first || d0 > last) return;
        var a = d0 < first ? first : d0, n = 0;
        for (var d = new Date(+a.slice(0, 4), +a.slice(5, 7) - 1, +a.slice(8, 10)); ymd(d) <= d1 && ymd(d) <= last && n < 62; d.setDate(d.getDate() + 1), n++) {
          var k = ymd(d); (byDay[k] = byDay[k] || []).push({ r: r, hm: k === d0 ? hm : '', cont: k !== d0, more: k !== d1, span: d0 !== d1 });
        }
      });
      var grid = el('div', 'cal-grid' + (week ? ' cal-grid-week' : '')), calCells = {}, wds = window.HK.weekdaysShort();
      if (!week) wds.forEach(function (w) { grid.appendChild(el('div', 'cal-wd', w)); });
      var fWd = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'long', day: 'numeric', month: 'short' });
      for (var i = 0; i < ndays; i++) {
        (function (day) {
          var ds = ymd(day), cell = el('div', 'cal-day' + (!week && day.getMonth() !== m0.getMonth() ? ' other' : '') + (ds === today ? ' today' : ''));
          calCells[ds] = cell; cell.dataset.day = ds;
          var top = el('div', 'cal-top'); top.appendChild(el('span', 'cal-num', week ? fWd.format(day) : String(day.getDate())));
          if (editable) {
            var add = el('button', 'cal-add', '+'); add.type = 'button'; add.title = T('Eintrag am {date}', { date: day.toLocaleDateString(window.SAGA_LOCALE) });
            add.setAttribute('aria-label', add.title);
            add.addEventListener('click', function () { var pr = {}; pr[dp.id] = ds; newRow(pr); });
            top.appendChild(add);
          }
          cell.appendChild(top);
          (byDay[ds] || []).sort(function (x, y) { return (x.cont === y.cont ? 0 : x.cont ? -1 : 1) || (x.hm < y.hm ? -1 : x.hm > y.hm ? 1 : 0); }).forEach(function (it) {
            var r = it.r, b = tint(el('button', 'cal-item' + (it.span ? ' cal-span' : '') + (it.cont ? ' cal-cont' : '') + (it.more ? ' cal-more' : '')), r); b.type = 'button'; b.title = r.title || T('Unbenannt');
            if (it.hm) b.appendChild(el('span', 'cal-hm', fHM.format(new Date(2000, 0, 1, +it.hm.slice(0, 2), +it.hm.slice(3, 5)))));
            if (r.icon) b.appendChild(icoNode(r.icon, '', 'cal-ic'));
            b.appendChild(el('span', 'cal-it', r.title || T('Unbenannt')));
            if (r.blocked) b.appendChild(blockedMark(r));
            b.addEventListener('click', function () { openRowUI(r.id); });
            if (editable && !it.cont) {
              b.draggable = true;
              b.addEventListener('dragstart', function (e) { calDrag = r.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData(ROW_DRAG, String(r.id)); b.classList.add('dragging'); });
              b.addEventListener('dragend', function () { calDrag = null; b.classList.remove('dragging'); });
            }
            cell.appendChild(b);
          });
          if (editable) {
            cell.addEventListener('dragover', function (e) { if (calDrag) { e.preventDefault(); cell.classList.add('over'); } });
            cell.addEventListener('dragleave', function (e) { if (!cell.contains(e.relatedTarget)) cell.classList.remove('over'); });
            cell.addEventListener('drop', cell.hkDrop = function (e) {
              e.preventDefault(); cell.classList.remove('over');
              var r = DB.rows.find(function (x) { return x.id === calDrag; }); calDrag = null;
              var nv = r && moveDate(r.props[dp.id], ds);
              if (r && nv && r.props[dp.id] !== nv) setProp(r, dp.id, nv).then(renderDb);
            });
          }
          grid.appendChild(cell);
        })(new Date(start.getFullYear(), start.getMonth(), start.getDate() + i));
      }
      wrap.appendChild(grid);
      if (v.ext && window.HKCal) {
        HKCal.load(start, new Date(start.getFullYear(), start.getMonth(), start.getDate() + ndays)).then(function (d) {
          var map = HKCal.byDay(d.events);
          Object.keys(map).forEach(function (k) {
            if (calCells[k]) map[k].forEach(function (e) { calCells[k].appendChild(HKCal.chip(e, function (ev) { HKCal.eventDialog(ev, {}, renderDb); })); });
          });
        }).catch(function (err) { HK.toast(T('Termine nicht geladen: {err}', { err: err.message })); });
      }
      if (noDate) wrap.appendChild(el('div', 'cal-nodate', (noDate === 1 ? T('1 Eintrag') : T('{n} Einträge', { n: noDate })) + ' ' + T('ohne „{name}“ (in Tabelle/Liste sichtbar)', { name: dp.name })));
      return wrap;
    }
    // Kalender: Eintrag auf einen anderen Tag ziehen - Uhrzeit und Dauer (Zeitraum) bleiben erhalten
    function moveDate(v, ds) {
      if (typeof v !== 'string' || v.length <= 10) return ds;
      var ps = v.split('/'), a = dtDate(ps[0]); if (!a) return ds;
      var day0 = ymd(a.d), shift = Math.round((new Date(ds + 'T12:00:00') - new Date(day0 + 'T12:00:00')) / 864e5);
      function mv(s) {
        var d = dtDate(s); if (!d) return s;
        var nd = new Date(d.d.getFullYear(), d.d.getMonth(), d.d.getDate() + shift, d.d.getHours(), d.d.getMinutes());
        return d.time ? localStamp(ymd(nd), String(nd.getHours()).padStart(2, '0') + ':' + String(nd.getMinutes()).padStart(2, '0')) : ymd(nd);
      }
      return ps.map(mv).join('/');
    }

    // 2.5 (Paket 1 E4): Zeitleiste/Gantt - Balken von Beginn (date_by) bis Ende (end_by oder Zeitraum im Datum), Skalen
    // Tag/Woche/Monat/Quartal, Gruppen wie Tabelle (view.group), Ziehen verschiebt bzw. verlaengert (normaler Zeilen-PATCH,
    // nur mit Bearbeiten-Recht), Abhaengigkeiten ("blockiert durch") als Pfeile, Eintraege ohne Termin darunter.
    var TL_SCALES = { day: { px: 40, n: 42, step: 14 }, week: { px: 16, n: 126, step: 28 }, month: { px: 5, n: 396, step: 3 }, quarter: { px: 2, n: 820, step: 12 } };
    var tlSeq = 0;
    function tlDate(n) { var s = dayIso(n); return new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)); }
    function tlDay(d) { return dayNum(d.getFullYear(), d.getMonth() + 1, d.getDate()); }
    function tlAlign(sc, n) {                     // Fensterbeginn passend zur Skala (Montag, Monatserster, Quartalserster)
      var d = tlDate(n);
      if (sc === 'week') return n - (d.getDay() + 6) % 7;
      if (sc === 'month') return dayNum(d.getFullYear(), d.getMonth() + 1, 1);
      if (sc === 'quarter') return dayNum(d.getFullYear(), d.getMonth() - d.getMonth() % 3 + 1, 1);
      return n;
    }
    function tlShift(sc, n, dir) {                // eine Seite vor/zurueck
      var S = TL_SCALES[sc];
      if (sc === 'month' || sc === 'quarter') { var d = tlDate(n); return dayNum(d.getFullYear(), d.getMonth() + 1 + dir * S.step, 1); }
      return n + dir * S.step;
    }
    function isoWeek(d) {
      var t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())), wd = t.getUTCDay() || 7;
      t.setUTCDate(t.getUTCDate() + 4 - wd);
      return Math.ceil(((t - Date.UTC(t.getUTCFullYear(), 0, 1)) / 864e5 + 1) / 7);
    }
    function shiftPart(s, n) {                    // ein Datumsteil um n Tage - Uhrzeit (Ortszeit) bleibt
      var d = dtDate(s); if (!d) return s;
      var nd = new Date(d.d.getFullYear(), d.d.getMonth(), d.d.getDate() + n, d.d.getHours(), d.d.getMinutes());
      return d.time ? localStamp(ymd(nd), String(nd.getHours()).padStart(2, '0') + ':' + String(nd.getMinutes()).padStart(2, '0')) : ymd(nd);
    }
    function setProps(row, patch) {               // mehrere Eigenschaften einer Zeile in EINEM PATCH (Zeitleiste: Beginn + Ende)
      if (ro()) return Promise.resolve();
      return api('PATCH', '/api/notes/' + row.id, { props: patch }).then(function (d) {
        wgSoon();
        Object.keys(patch).forEach(function (k) { var x = patch[k]; if (x === null || x === '') delete row.props[k]; else row.props[k] = x; });
        applyCalc(row, d);
      }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
    }
    function renderTimeline() {
      var v = curView(), wrap = el('div', 'tl'), sp = propById(v.date_by), ep = v.end_by ? propById(v.end_by) : null;
      if (!sp || !(sp.type === 'date' || AUTO[sp.type])) {
        sp = DB.schema.props.find(function (p) { return p.type === 'date'; });
        if (sp && !ro() && !viewsLocked()) { v.date_by = sp.id; saveSchemaSoon(); }
      }
      if (!sp) {
        wrap.appendChild(el('p', 'nt-empty', T('Für eine Zeitleiste braucht die Datenbank eine Datumsspalte.')));
        if (!ro()) {
          var mk = el('button', 'btn', T('Datumsspalte anlegen')); mk.type = 'button';
          mk.addEventListener('click', function () { var p = { id: rid(), name: T('Datum'), type: 'date' }; DB.schema.props.push(p); v.date_by = p.id; saveSchema().then(renderDb); });
          wrap.appendChild(mk);
        }
        return wrap;
      }
      if (ep && (ep.type !== 'date' || ep.id === sp.id)) ep = null;
      var sc = TL_SCALES[v.scale] ? v.scale : 'week', S = TL_SCALES[sc], px = S.px, now = new Date(), today = tlDay(now);
      var editable = !ro() && sp.type === 'date', LW = window.matchMedia && matchMedia('(max-width:560px)').matches ? 120 : 220;
      if (DB.tlScale !== sc || DB.tlStart == null) { DB.tlScale = sc; DB.tlStart = tlAlign(sc, today - Math.round(S.n / 5)); }
      var w0 = DB.tlStart, nd = S.n, w1 = w0 + nd - 1;
      // Kopf: Navigation, Zeitraum, Heute, Skala
      var head = el('div', 'cal-head tl-head');
      [['‹', -1, T('Zurück')], ['›', 1, T('Weiter')]].forEach(function (x, i) {
        var b = el('button', 'icon-btn cal-nav tl-nav', x[0]); b.type = 'button'; b.setAttribute('aria-label', x[2]); b.dataset.dir = String(x[1]);
        b.addEventListener('click', function () { DB.tlStart = tlShift(sc, w0, x[1]); renderDb(); });
        if (i === 0) head.appendChild(b);
        else { head.appendChild(el('span', 'cal-title tl-title', fDate2.format(tlDate(w0)) + ' – ' + fDate2.format(tlDate(w1)))); head.appendChild(b); }
      });
      var tb = el('button', 'db-chip cal-today tl-today', T('Heute')); tb.type = 'button';
      tb.addEventListener('click', function () { DB.tlStart = tlAlign(sc, today - Math.round(S.n / 5)); renderDb(); }); head.appendChild(tb);
      var seg = el('span', 'cal-seg'); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', T('Skala'));
      [['day', T('Tag')], ['week', T('Woche')], ['month', T('Monat')], ['quarter', T('Quartal')]].forEach(function (x) {
        var b = el('button', 'db-chip cal-range tl-scale' + (sc === x[0] ? ' on' : ''), x[1]); b.type = 'button'; b.dataset.scale = x[0];
        b.setAttribute('aria-pressed', sc === x[0] ? 'true' : 'false');
        b.addEventListener('click', function () {
          if (sc === x[0]) return;
          var mid = w0 + Math.round(nd / 2); v.scale = x[0]; DB.tlScale = x[0];
          DB.tlStart = tlAlign(x[0], mid - Math.round(TL_SCALES[x[0]].n / 2));
          if (viewsLocked() || ro()) renderDb(); else saveSchema().then(renderDb);
        });
        seg.appendChild(b);
      });
      head.appendChild(seg);
      if (editable) {
        var nb = el('button', 'db-chip tl-new', '+ ' + T('Neu')); nb.type = 'button';
        nb.addEventListener('click', function () { var pr = {}; pr[sp.id] = ymd(now); newRow(pr); }); head.appendChild(nb);
      }
      head.appendChild(el('span', 'cal-src', ep ? T('von „{a}“ bis „{b}“', { a: sp.name, b: ep.name }) : T('nach „{name}“', { name: sp.name })));
      wrap.appendChild(head);
      // Zeilen mit Zeitraum (Tagesnummern, Ortszeit)
      function span(r) {
        var a = null, b = null, sv = propValue(sp, r);
        if (sv) {
          if (AUTO[sp.type]) { a = b = relDay(isoDay(sv)); }
          else { var ds = daySpan(sv); if (ds) { a = ds[0]; b = ds[1]; } }
        }
        if (ep && (r.props || {})[ep.id]) {     // leerer Wert: kein Datum (daySpan('') ergaebe einen Tag im Jahr 1899)
          var es = daySpan((r.props || {})[ep.id]);
          if (es) { if (a == null) a = es[0]; b = Math.max(a, es[1]); }
        }
        return a == null ? null : [a, Math.max(a, b == null ? a : b)];
      }
      var rows = sortedRows(), dated = [], undated = [];
      rows.forEach(function (r) { var s = span(r); if (s) { r._tl = s; dated.push(r); } else undated.push(r); });
      var g = v.group && propById(v.group), sections = groupable(g) ? groupCols(dated, g, v.group_status).filter(function (c) { return c.rows.length; }) : [{ o: undefined, rows: dated }];
      var AX = 36, GH = 28, RH = 30, W = nd * px;
      var scroll = el('div', 'tl-scroll'), grid = el('div', 'tl-grid'); grid.style.width = (LW + W) + 'px'; grid.style.setProperty('--tl-lw', LW + 'px');
      // Achse: Beschriftung je Einheit (Tag / Woche / Monat / Quartal)
      var axis = el('div', 'tl-axis'), corner = el('div', 'tl-corner', ''), ticks = el('div', 'tl-ticks'), lines = [];
      ticks.style.width = W + 'px'; axis.appendChild(corner); axis.appendChild(ticks);
      var fMon = new Intl.DateTimeFormat(window.SAGA_LOCALE, { month: 'short' }), fMonY = new Intl.DateTimeFormat(window.SAGA_LOCALE, { month: 'short', year: 'numeric' });
      var fWd = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'narrow' });
      for (var n = w0; n <= w1; n++) {
        var d = tlDate(n), lab = null, major = false;
        if (sc === 'day') { lab = fWd.format(d) + ' ' + d.getDate(); major = d.getDate() === 1; if (major) lab = fMonY.format(d); }
        else if (sc === 'week') { if (d.getDay() === 1) { lab = T('KW {n}', { n: isoWeek(d) }); major = d.getDate() <= 7; } }
        else if (sc === 'month') { if (d.getDate() === 1) { lab = d.getMonth() === 0 ? fMonY.format(d) : fMon.format(d); major = d.getMonth() === 0; } }
        else if (d.getDate() === 1 && d.getMonth() % 3 === 0) { lab = 'Q' + (d.getMonth() / 3 + 1) + ' ' + d.getFullYear(); major = d.getMonth() === 0; }
        if (lab !== null) {
          var tk = el('div', 'tl-tick' + (major ? ' major' : '') + (n === today && sc === 'day' ? ' today' : ''), lab);
          tk.style.left = ((n - w0) * px) + 'px'; tk.style.width = (sc === 'day' ? px : 0) ? px + 'px' : ''; ticks.appendChild(tk); lines.push([n, major]);
        }
      }
      grid.appendChild(axis);
      var body = el('div', 'tl-body'); grid.appendChild(body);
      var pos = {}, y = 0, blocked = [];
      sections.forEach(function (c) {
        if (c.o !== undefined) {
          var gh = el('div', 'tl-group'); gh.appendChild(c.o ? groupChip(c.o, g) : el('span', 'board-none', T('Ohne {name}', { name: g.name })));
          gh.appendChild(el('span', 'board-n', String(c.rows.length))); body.appendChild(gh); y += GH;
        }
        c.rows.forEach(function (r) {
          var row = el('div', 'tl-row'); row.dataset.id = r.id;
          var lbl = el('button', 'tl-label'); lbl.type = 'button'; lbl.title = r.title || T('Unbenannt');
          if (r.icon) lbl.appendChild(icoNode(r.icon, '', 'cal-ic'));
          lbl.appendChild(el('span', 'tl-lt', r.title || T('Unbenannt')));
          lbl.addEventListener('click', function () { openRowUI(r.id); });
          var lane = el('div', 'tl-lane'); lane.style.width = W + 'px';
          var s = r._tl, a = Math.max(s[0], w0), b = Math.min(s[1], w1);
          pos[r.id] = { x0: (s[0] - w0) * px, x1: (s[1] - w0 + 1) * px, y: y + RH / 2, vis: s[1] >= w0 && s[0] <= w1 };
          if (s[1] >= w0 && s[0] <= w1) {
            var bar = tint(el('div', 'tl-bar' + (s[0] < w0 ? ' cut-l' : '') + (s[1] > w1 ? ' cut-r' : '') + (r.blocked ? ' tl-blocked' : '')), r);
            bar.style.left = ((a - w0) * px) + 'px'; bar.style.width = Math.max(px, (b - a + 1) * px) + 'px';
            bar.tabIndex = 0; bar.setAttribute('role', 'button'); bar.dataset.id = r.id;
            var sv = propValue(sp, r), ev = ep ? (r.props || {})[ep.id] : null;
            bar.title = (r.title || T('Unbenannt')) + ' · ' + (AUTO[sp.type] ? fDate2.format(new Date(sv * 1000)) : dateText(sv)) + (ev ? ' → ' + dateText(ev) : '');
            bar.setAttribute('aria-label', bar.title);
            var bt = el('span', 'tl-bt', r.title || T('Unbenannt')); bar.appendChild(bt);
            if (r.blocked) bar.insertBefore(blockedMark(r), bt);
            if (editable) {
              bar.classList.add('tl-edit');
              if (s[0] >= w0) bar.appendChild(el('span', 'tl-h tl-h-l'));
              if (s[1] <= w1) bar.appendChild(el('span', 'tl-h tl-h-r'));
              tlDrag(bar, r, px);
            } else bar.addEventListener('click', function () { openRowUI(r.id); });
            bar.addEventListener('keydown', function (e) {
              if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openRowUI(r.id); return; }
              if (editable && e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
                e.preventDefault(); var k = e.key === 'ArrowLeft' ? -1 : 1, unit = sc === 'day' ? 1 : 7;
                tlApply(r, e.shiftKey ? 'end' : 'move', k * unit);
              }
            });
            lane.appendChild(bar);
          }
          row.appendChild(lbl); row.appendChild(lane); body.appendChild(row); y += RH;
        });
      });
      if (!dated.length) body.appendChild(el('p', 'nt-empty tl-empty', T('Keine Einträge mit „{name}“.', { name: sp.name })));
      // Gitterlinien, Heute-Linie, Abhaengigkeiten (SVG ueber den Bahnen)
      var over = el('div', 'tl-over'); over.style.width = W + 'px';
      lines.forEach(function (x) { var ln = el('div', 'tl-line' + (x[1] ? ' major' : '')); ln.style.left = ((x[0] - w0) * px) + 'px'; over.appendChild(ln); });
      if (today >= w0 && today <= w1) { var tl = el('div', 'tl-now'); tl.style.left = ((today - w0) * px + px / 2) + 'px'; tl.title = T('Heute'); over.appendChild(tl); }
      body.appendChild(over);
      var deps = v.deps ? propById(v.deps) : (v.arrows === false ? null : DB.schema.props.find(function (p) { return p.type === 'relation' && p.target === DB.id && p.role === 'blocked_by'; }));
      if (deps) {
        var NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), mid = 'tlarr' + (++tlSeq), paths = 0;
        svg.setAttribute('class', 'tl-deps'); svg.setAttribute('width', W); svg.setAttribute('height', Math.max(y, 1)); svg.setAttribute('aria-hidden', 'true');
        var defs = document.createElementNS(NS, 'defs'), mkr = document.createElementNS(NS, 'marker'), tri = document.createElementNS(NS, 'path');
        mkr.setAttribute('id', mid); mkr.setAttribute('viewBox', '0 0 8 8'); mkr.setAttribute('refX', '7'); mkr.setAttribute('refY', '4');
        mkr.setAttribute('markerWidth', '7'); mkr.setAttribute('markerHeight', '7'); mkr.setAttribute('orient', 'auto');
        tri.setAttribute('d', 'M0,0 L8,4 L0,8 z'); mkr.appendChild(tri); defs.appendChild(mkr); svg.appendChild(defs);
        dated.forEach(function (r) {
          ((r.props || {})[deps.id] || []).forEach(function (bid) {
            var A = pos[bid], B = pos[r.id]; if (!A || !B || (!A.vis && !B.vis)) return;
            var x1 = A.x1, y1 = A.y, x2 = B.x0, y2 = B.y, dx = Math.max(16, Math.abs(x2 - x1) / 2);
            var pth = document.createElementNS(NS, 'path');
            pth.setAttribute('d', 'M' + x1 + ',' + y1 + ' C' + (x1 + dx) + ',' + y1 + ' ' + (x2 - dx) + ',' + y2 + ' ' + (x2 - 1) + ',' + y2);
            pth.setAttribute('marker-end', 'url(#' + mid + ')'); pth.setAttribute('class', 'tl-dep' + (x2 < x1 ? ' late' : ''));
            pth.dataset.from = bid; pth.dataset.to = r.id; svg.appendChild(pth); paths++;
          });
        });
        if (paths) over.appendChild(svg);
      }
      scroll.appendChild(grid); wrap.appendChild(scroll);
      // Ziehen aus "ohne Termin" auf die Zeitleiste: Beginn = Tag unter dem Zeiger
      if (editable) {
        body.addEventListener('dragover', function (e) { if (DB.tlDragRow) { e.preventDefault(); body.classList.add('over'); } });
        body.addEventListener('dragleave', function (e) { if (!body.contains(e.relatedTarget)) body.classList.remove('over'); });
        body.addEventListener('drop', function (e) {
          body.classList.remove('over'); var r = DB.rows.find(function (x) { return x.id === DB.tlDragRow; }); DB.tlDragRow = null; if (!r) return;
          e.preventDefault();
          var n = w0 + Math.floor((e.clientX - body.getBoundingClientRect().left - LW) / px), pr = {}; if (n < w0) n = w0;
          pr[sp.id] = dayIso(n); setProps(r, pr).then(renderDb);
        });
      }
      if (undated.length) {
        var nd2 = el('details', 'tl-nodate'); nd2.open = undated.length <= 8;
        nd2.appendChild(el('summary', null, (undated.length === 1 ? T('1 Eintrag') : T('{n} Einträge', { n: undated.length })) + ' ' + T('ohne Termin')));
        var lst = el('div', 'tl-nodate-list');
        undated.forEach(function (r) {
          var b = tint(el('button', 'cal-item tl-ni'), r); b.type = 'button'; b.dataset.id = r.id;
          if (r.icon) b.appendChild(icoNode(r.icon, '', 'cal-ic'));
          b.appendChild(el('span', 'cal-it', r.title || T('Unbenannt')));
          b.addEventListener('click', function () { openRowUI(r.id); });
          if (editable) {
            b.draggable = true; b.title = T('Auf die Zeitleiste ziehen, um einen Termin zu setzen');
            b.addEventListener('dragstart', function (e) { DB.tlDragRow = r.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData(ROW_DRAG, String(r.id)); });
            b.addEventListener('dragend', function () { DB.tlDragRow = null; });
          }
          lst.appendChild(b);
        });
        nd2.appendChild(lst); wrap.appendChild(nd2);
      }
      function tlApply(r, mode, n) {            // Verschieben (move), Beginn (start) oder Ende (end) um n Tage
        if (!n) return;
        var pr = {}, sv = (r.props || {})[sp.id], ps = typeof sv === 'string' ? sv.split('/') : null;
        if (!ps) return;
        if (ep) {
          var ev = (r.props || {})[ep.id];
          if (mode === 'move') { pr[sp.id] = ps.map(function (x) { return shiftPart(x, n); }).join('/'); if (ev) pr[ep.id] = String(ev).split('/').map(function (x) { return shiftPart(x, n); }).join('/'); }
          else if (mode === 'start') {
            var ns = shiftPart(ps[0], n), endD = r._tl[1];
            if (relDay(ns.slice(0, 10)) > endD) ns = dayIso(endD);
            pr[sp.id] = ps.length === 2 ? ns + '/' + ps[1] : ns;
            if (ps.length === 2 && ns.slice(0, 10) > ps[1].slice(0, 10)) pr[sp.id] = ns;
          } else {
            var base = ev ? String(ev).split('/').pop() : ps[ps.length - 1], ne = shiftPart(base, n);
            if (ne.slice(0, 10) < dayIso(r._tl[0])) ne = dayIso(r._tl[0]);
            pr[ep.id] = ne;
          }
        } else {
          var a = ps[0], b = ps.length === 2 ? ps[1] : ps[0];
          if (mode === 'move') { a = shiftPart(a, n); b = ps.length === 2 ? shiftPart(b, n) : a; }
          else if (mode === 'start') { a = shiftPart(a, n); if (a.slice(0, 10) > b.slice(0, 10)) a = b; }
          else { b = shiftPart(b, n); if (b.slice(0, 10) < a.slice(0, 10)) b = a; }
          pr[sp.id] = a === b ? a : a + '/' + b;
        }
        return setProps(r, pr).then(renderDb);
      }
      function tlDrag(bar, r, px) {             // Zeiger: Balken ziehen = verschieben, Griffe = Beginn/Ende
        bar.addEventListener('pointerdown', function (e) {
          if (e.button !== 0) return;
          var mode = e.target.classList.contains('tl-h-l') ? 'start' : e.target.classList.contains('tl-h-r') ? 'end' : 'move';
          var x0 = e.clientX, L = parseFloat(bar.style.left), Wd = parseFloat(bar.style.width), moved = false, n = 0;
          try { bar.setPointerCapture(e.pointerId); } catch (ex) { /* aeltere Browser */ }
          e.preventDefault();
          function mv(ev) {
            var dx = ev.clientX - x0; if (Math.abs(dx) > 3) moved = true;
            n = Math.round(dx / px);
            if (mode === 'move') bar.style.left = (L + n * px) + 'px';
            else if (mode === 'start') { var k = Math.min(n, Wd / px - 1); bar.style.left = (L + k * px) + 'px'; bar.style.width = (Wd - k * px) + 'px'; }
            else bar.style.width = Math.max(px, Wd + n * px) + 'px';
            bar.classList.toggle('dragging', moved);
          }
          function up() {
            bar.removeEventListener('pointermove', mv); bar.removeEventListener('pointerup', up); bar.removeEventListener('pointercancel', up);
            bar.classList.remove('dragging');
            if (!moved) { openRowUI(r.id); return; }
            if (n) tlApply(r, mode, n); else renderDb();
          }
          bar.addEventListener('pointermove', mv); bar.addEventListener('pointerup', up); bar.addEventListener('pointercancel', up);
        });
      }
      return wrap;
    }

    function headOn(k) { var h = OPTS.getHead && OPTS.getHead(); return !h || h[k] !== false; }
    function embedHead() {
      var meta = byId(DB.id) || {}, h = el('div', 'embed-head');
      var b = el('button', 'embed-title'); b.type = 'button'; b.title = T('Als ganze Seite öffnen');
      b.appendChild(icoNode(meta.icon, '🗃️', 'embed-ic')); b.appendChild(document.createTextNode(' ' + label(meta)));
      b.addEventListener('click', function () { openPage(DB.id); });
      h.appendChild(b); return h;
    }
    var self = { boxEl: BOX, DB: DB, valueEditor: valueEditor, render: renderDb, reload: function () { return loadDb(); },
             load: function (id, schema) { DB.id = id; DB.rows = []; DB.schema = schema || { props: [] }; return loadDb(); } };
    if (BOX) LIVE_DBS.push(self);
    return self;
  }
  // Bughunt P02/P11: Schatten-Hinweise der waagrechten Scrollbereiche gesammelt je Frame - erst alle messen, dann alle
  // Klassen setzen (vorher je Bereich lesen/schreiben im Wechsel = erzwungenes Layout, ~1 s bei 20 eingebetteten DBs)
  // und ein gemeinsamer ResizeObserver, der entfernte Bereiche wieder loslaesst (vorher je Bereich einer, nie getrennt).
  var SH_Q = [], SH_RAF = 0;
  var SH_RO = window.ResizeObserver ? new ResizeObserver(function (es) { es.forEach(function (e) { scrollHintQ(e.target); }); }) : null;
  function scrollHintQ(sc) {
    if (SH_Q.indexOf(sc) < 0) SH_Q.push(sc);
    if (!SH_RAF) SH_RAF = requestAnimationFrame(function () {
      var q = SH_Q; SH_Q = []; SH_RAF = 0;
      var m = q.map(function (x) {
        if (!x.isConnected) { if (SH_RO && x._shOn) SH_RO.unobserve(x); return null; }   // erst nach dem Einhaengen loslassen
        x._shOn = true;
        return [x.scrollLeft > 1, x.scrollLeft + x.clientWidth < x.scrollWidth - 1];
      });
      q.forEach(function (x, i) { if (m[i]) { x.classList.toggle('sc-l', m[i][0]); x.classList.toggle('sc-r', m[i][1]); } });
    });
  }
  var LIVE_DBS = [];
  function refreshDbViews(dbId) {          // alle sichtbaren Ansichten dieser Datenbank (Seite + eingebettete) neu laden
    LIVE_DBS = LIVE_DBS.filter(function (v) { return v.DB && v.render && document.body.contains(v.boxEl || document.body); });
    LIVE_DBS.forEach(function (v) { if (v.DB.id === dbId) v.reload(); });
    wgSoon();                                // fix27 #3: Widgets aus dieser Datenbank gleich mitrechnen
  }
  // Live (BUG-049, BUG-001): Zeile oder Schema der Datenbank anderswo geaendert -> Ansichten neu laden. Wird gerade
  // eine Zelle bearbeitet, erst danach (die eigene Eingabe geht nicht verloren)
  var dbLiveT = {};
  function dbLiveReload(dbId) {
    clearTimeout(dbLiveT[dbId]);
    dbLiveT[dbId] = setTimeout(function () {
      var a = document.activeElement;
      var editing = a && a !== document.body && LIVE_DBS.some(function (v) {
        return v.DB.id === dbId && v.boxEl && v.boxEl.contains(a) && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable);
      });
      if (editing || document.querySelector('.menu:not([hidden])')) { dbLiveReload(dbId); return; }
      refreshDbViews(dbId);
    }, 400);
  }
  document.addEventListener('hk-note-changed', function (e) {
    var d = e.detail || {};
    if (d.id && !d.gone && LIVE_DBS.some(function (v) { return v.DB.id === d.id; })) dbLiveReload(d.id);
  });
  // db.rows (docs/APP-API-LIVE.md): Eintraege geaendert - kommt an alle mit Zugriff, auch ohne Anwesenheit auf der Datenbank.
  // Eingebettete Datenbank-Bloecke anderer Seiten (Bug 2122: Titelbild = Kartenbild der Galerie) und Widgets mit dieser
  // Quelle laden nach; die Datenbank-Seite selbst bekommt daneben note.changed mit row (dbLiveReload buendelt beides)
  document.addEventListener('hk-db-rows', function (e) {
    var id = (e.detail || {}).db;
    if (!id) return;
    if (LIVE_DBS.some(function (v) { return v.DB.id === id && v.boxEl && v.boxEl.isConnected; })) { dbLiveReload(id); return; }
    var wg = false; WG.forEach(function (x) {         // eine Quelle (cfg.db) oder mehrere ("Demnaechst": cfg.dbs)
      var c = x.w && x.w.isConnected && x.data && x.data.cfg;
      if (c && (c.db === id || (Array.isArray(c.dbs) && c.dbs.some(function (s) { return s && s.db === id; })))) wg = true;
    });
    if (wg) wgSoon();
  });

  function renderProps(parent) {
    var box = $('pg-props'); box.textContent = ''; box.hidden = false;
    var inst = makeDbView(null); inst.DB.id = parent.id; inst.DB.schema = parent.schema || { props: [] };   // neue Optionen -> richtige Datenbank
    var row = { id: S.cur.id, props: S.cur.props || {}, created: S.cur.created, updated: S.cur.updated };
    addPeople(S.cur.people);
    ((parent.schema || {}).props || []).forEach(function (p) {
      var line = el('div', 'prop-line');
      line.appendChild(withTypeIc('prop-name', p, p.name));
      line.appendChild(inst.valueEditor(p, row, function () { S.cur.props = row.props; renderProps(parent); }, true));
      box.appendChild(line);
    });
    var back = el('button', 'linkbtn prop-back', '← ' + (ti(parent.icon) ? ti(parent.icon) + ' ' : '') + label(parent)); back.type = 'button';
    back.addEventListener('click', function () { openPage(parent.id); });
    box.appendChild(back);
  }

  // Ansicht nach dem Oeffnen einer Seite umschalten: Datenbank / Zeile / normale Seite
  var pageDb = null;
  function applyKind() {
    $('pg-db').hidden = true; $('pg-props').hidden = true; $('pg-editor').hidden = false;
    if (!S.cur) return;
    if (S.cur.kind === 'database') {
      $('pg-editor').hidden = true; $('pg-backlinks').hidden = true; $('pg-db').hidden = false;
      pageDb = pageDb || makeDbView($('pg-db')); return pageDb.load(S.cur.id, S.cur.schema);
    }
    var par = S.cur.parent_id && byId(S.cur.parent_id);
    if (par && par.kind === 'database') {
      return api('GET', '/api/notes/' + par.id).then(function (d) { if (S.cur && S.cur.parent_id === d.id) renderProps(d); });
    }
  }
  function newDatabase(parentId) {
    return save().then(function () { return api('POST', '/api/notes', { kind: 'database', title: T('Neue Datenbank'), icon: '🗃️', parent_id: parentId || null }); })
      .then(function (d) { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList().then(function () { return openPage(d.id); }); })
      .then(function () { $('pg-title').focus(); $('pg-title').select(); })
      .catch(function (err) { HK.toast(T('Datenbank nicht angelegt: {err}', { err: err.message })); });
  }


  // --- Bild-Icons und Titelbilder ------------------------------------------------
  function isImg(icon) { return typeof icon === 'string' && (icon.indexOf('/files/') === 0 || icon.indexOf('/api/fed/files/') === 0 || isSiegel(icon)); }
  // 2.5 (Bug 2156): Saga-Siegel - mitgelieferte SVGs (/siegel/<farbe>/<motiv>.svg), ohne ?w= geladen (Vektor)
  function isSiegel(icon) { return typeof icon === 'string' && /^\/siegel\/(weinrot|smaragd|elfenbein)\/[a-z]{2,20}\.svg$/.test(icon); }
  // eigene Bilder verkleinert laden (Server erzeugt WebP-Vorschau einmal und merkt sie sich)
  function thumb(u, w) { return typeof u === 'string' && /^(\/files|\/api\/fed\/files\/-[0-9]+)\/[0-9a-f]{24}$/.test(u) ? u + '?w=' + w : u; }
  function ti(icon) { return isImg(icon) ? '' : (icon || ''); }          // Icon fuer reine Textstellen
  function icoNode(icon, fallback, cls) {                                 // Icon als Element (Emoji oder Bild)
    if (isImg(icon)) { var i = el('img', (cls || '') + ' ic-img'); i.decoding = 'async'; i.src = thumb(icon, 160); i.alt = ''; return i; }
    return el('span', cls || '', icon || fallback || '');
  }
  function showIcon(icon) {
    var b = $('pg-icon'); b.textContent = '';
    if (isImg(icon)) b.appendChild(icoNode(icon, '', 'page-icon-img')); else b.textContent = icon || '';
    b.classList.toggle('empty', !icon);
    b.hidden = !icon && (readOnly() || !remCap(S.cur, 'db'));   // "+ Icon" nur, wenn man es setzen darf (BUG-093; fremde Server: 2.3)
  }
  function uploadImage(file) {
    var fd = new FormData(); fd.append('image', file);
    return fetch('/api/files', { method: 'POST', credentials: 'same-origin', headers: Object.assign({}, UPH), body: fd })
      .then(function (r) { return r.json().then(function (d) { if (!r.ok || !d.success) throw new Error(d.error || ('HTTP ' + r.status)); return d.file.url; }); });
  }
  var filePurpose = null;
  function pickImage(purpose) { filePurpose = purpose; $('pg-file').value = ''; $('pg-file').click(); }
  $('pg-file').addEventListener('change', function () {
    var f = this.files && this.files[0], purpose = filePurpose; if (!f || !S.cur) return;
    var id = S.cur.id;
    HK.toast(T('Lade Bild hoch …'));
    uploadImage(f).then(function (url) {
      if (purpose === 'icon') return api('PATCH', '/api/notes/' + id, { icon: url }).then(function () { setIconLocal(id, url); });
      return api('PATCH', '/api/notes/' + id, { cover: url, cover_pos: 50 }).then(function () {
        if (S.cur && S.cur.id === id) { S.cur.cover = url; S.cur.cover_pos = 50; showCover(); }
      });
    }).then(function () { HK.toast(T('Bild gespeichert')); }).catch(function (err) { HK.toast(T('Bild nicht gespeichert: {err}', { err: err.message })); });
  });
  function setIconLocal(id, icon) {
    if (S.cur && S.cur.id === id) { S.cur.icon = icon; showIcon(icon); }
    var p = byId(id); if (p) p.icon = icon; renderTree(); renderCrumbs(); setLocation();
  }

  function showCover() {
    var c = $('pg-cover'), has = !!(S.cur && S.cur.cover);
    c.hidden = !has; $('pg-addcover').hidden = has;
    if (has) { $('pg-cover-img').src = thumb(S.cur.cover, 2000); $('pg-cover-img').style.objectPosition = 'center ' + (S.cur.cover_pos == null ? 50 : S.cur.cover_pos) + '%'; }
    c.classList.remove('moving'); $('pg-cover-move').textContent = T('Verschieben');
  }
  // Titelbild: Galerie, Zufall, hochladen oder aus Immich (2.5: Galerie = mitgelieferte gemeinfreie Bilder + Admin-Uploads)
  function setCover(url, pos, msg) {
    var id = S.cur.id;
    return api('PATCH', '/api/notes/' + id, { cover: url, cover_pos: pos }).then(function () {
      if (S.cur && S.cur.id === id) { S.cur.cover = url; S.cur.cover_pos = pos; showCover(); }
      if (msg) HK.toast(msg);
    }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  }
  var coverList = null;
  function covers() {                                  // Liste einmal je Laden der Seite (Admin-Aenderungen: neu laden)
    if (!coverList) coverList = api('GET', '/api/covers').catch(function (e) { coverList = null; throw e; });
    return coverList;
  }
  function galleryOf(d) {                              // fremde Instanz: nur mitgelieferte Bilder (gibt es dort genauso)
    return (d.covers || []).filter(function (c) { return !(S.cur && remoteId(S.cur.id)) || c.builtin; });
  }
  function isGallery(u) { return typeof u === 'string' && /^\/covers\/[a-z0-9][a-z0-9-]*\.jpg$/.test(u); }
  function randomCover() {
    covers().then(function (d) {
      var list = galleryOf(d).filter(function (c) { return !S.cur || c.url !== S.cur.cover; });
      if (!list.length) { HK.toast(T('Keine Bilder in der Galerie.')); return; }
      var c = list[Math.floor(Math.random() * list.length)];
      setCover(c.url, c.pos);
    }).catch(function (err) { HK.toast(err.message); });
  }
  function coverCredit(c) { return [c.artist, c.date].filter(Boolean).join(', '); }
  function galleryDialog() {
    covers().then(function (d) {
      var list = galleryOf(d);
      openModal(T('Titelbild-Galerie'), function (box) {
        var body = el('div', 'cg-body'); box.appendChild(body);
        var top = el('div', 'cg-top');
        var rnd = el('button', 'btn'); rnd.type = 'button'; rnd.appendChild(HK.iconBox('i:refresh', 'cg-ic', 16)); rnd.appendChild(document.createTextNode(T('Zufällig')));
        rnd.addEventListener('click', function () { closeModal(); randomCover(); });
        top.appendChild(rnd); body.appendChild(top);
        if (!list.length) { body.appendChild(el('p', 'hk-hint', T('Keine Bilder in der Galerie.'))); return; }
        (d.groups || []).forEach(function (g) {
          var items = list.filter(function (c) { return (c.group || '') === g.id; });
          if (!items.length) return;
          var sec = el('section', 'cg-group'); sec.appendChild(el('h3', 'cg-h', g.label));
          var strip = el('div', 'cg-strip'); strip.setAttribute('role', 'list');
          items.forEach(function (c) {
            var b = el('button', 'cg-item' + (S.cur && S.cur.cover === c.url ? ' on' : '')); b.type = 'button'; b.setAttribute('role', 'listitem');
            var cr = coverCredit(c);
            b.title = c.title + (cr ? ' – ' + cr : '');
            b.setAttribute('aria-label', b.title);
            var im = el('img'); im.src = c.thumb; im.alt = ''; im.loading = 'lazy'; im.decoding = 'async';
            im.style.objectPosition = 'center ' + c.pos + '%';
            b.appendChild(im);
            var cap = el('span', 'cg-cap'); cap.appendChild(el('span', 'cg-t', c.title)); if (cr) cap.appendChild(el('span', 'cg-a', cr));
            b.appendChild(cap);
            b.addEventListener('click', function () { closeModal(); setCover(c.url, c.pos); });
            strip.appendChild(b);
          });
          sec.appendChild(strip); body.appendChild(sec);
        });
        if (d.source) body.appendChild(el('p', 'hk-hint cg-src', T('Mitgelieferte Kunstwerke: gemeinfrei, {src}. Die Saga-Bilder sind KI-generiert.', { src: d.source })));
      });
    }).catch(function (err) { HK.toast(err.message); });
  }
  function coverAbout() {
    covers().then(function (d) {
      var c = (d.covers || []).filter(function (x) { return S.cur && x.url === S.cur.cover; })[0];
      openModal(T('Über dieses Bild'), function (body) {
        if (!c) { body.appendChild(el('p', 'hk-hint', T('Ein Bild aus der Titelbild-Galerie (nicht mehr zur Auswahl).'))); return; }
        body.appendChild(el('p', 'cg-about-t', c.title));
        var cr = coverCredit(c); if (cr) body.appendChild(el('p', null, cr));
        if (c.source) body.appendChild(el('p', 'hk-hint', c.source));
        if (c.source_url) {
          var a = el('a', null, T('Zur Quelle ↗')); a.href = c.source_url; a.target = '_blank'; a.rel = 'noopener noreferrer';
          body.appendChild(el('p')).appendChild(a);
        }
      }, true);
    }).catch(function (err) { HK.toast(err.message); });
  }
  function coverMenu(btn) {
    HK.openMenu(btn, function (m) {
      m.appendChild(HK.menuItem(T('Galerie …'), galleryDialog, { ic: 'gallery' }));
      m.appendChild(HK.menuItem(T('Zufällig'), randomCover, { ic: 'refresh' }));
      m.appendChild(HK.menuItem(T('Bild hochladen …'), function () { pickImage('cover'); }, { ic: 'upload' }));
      if (HK.immichPick && !foreign()) m.appendChild(HK.menuItem(T('Aus Immich …'), function () {      // Immich ist das eigene Konto
        HK.immichPick(function (url) { setCover(url, 50, T('Titelbild gespeichert')); });
      }, { ic: 'camera' }));
      if (S.cur && isGallery(S.cur.cover)) m.appendChild(HK.menuItem(T('Über dieses Bild'), coverAbout, { ic: 'help' }));
    });
  }
  $('pg-addcover').addEventListener('click', function () { coverMenu(this); });
  $('pg-cover-change').addEventListener('click', function () { coverMenu(this); });
  $('pg-cover-del').addEventListener('click', function () {
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, { cover: null }).then(function () { if (S.cur && S.cur.id === id) { S.cur.cover = ''; showCover(); } })
      .catch(function (err) { HK.toast(T('Nicht entfernt: {err}', { err: err.message })); });
  });
  // Verschieben: Bild senkrecht ziehen (wie "Reposition" in Notion), "Fertig" speichert
  var mv = null;
  $('pg-cover-move').addEventListener('click', function () {
    var c = $('pg-cover');
    if (c.classList.contains('moving')) {
      c.classList.remove('moving'); this.textContent = T('Verschieben');
      var id = S.cur.id, pos = S.cur.cover_pos;
      api('PATCH', '/api/notes/' + id, { cover_pos: pos }).catch(function (err) { HK.toast(T('Position nicht gespeichert: {err}', { err: err.message })); });
    } else { c.classList.add('moving'); this.textContent = T('Fertig'); }
  });
  $('pg-cover-img').addEventListener('pointerdown', function (e) {
    if (!$('pg-cover').classList.contains('moving')) return;
    e.preventDefault(); this.setPointerCapture(e.pointerId);
    mv = { y: e.clientY, pos: S.cur.cover_pos == null ? 50 : S.cur.cover_pos, h: this.getBoundingClientRect().height };
  });
  $('pg-cover-img').addEventListener('pointermove', function (e) {
    if (!mv) return;
    var pos = Math.max(0, Math.min(100, mv.pos - (e.clientY - mv.y) / mv.h * 100));
    S.cur.cover_pos = Math.round(pos * 10) / 10; this.style.objectPosition = 'center ' + S.cur.cover_pos + '%';
  });
  $('pg-cover-img').addEventListener('pointerup', function () { mv = null; });
  $('pg-cover-img').addEventListener('pointercancel', function () { mv = null; });

  // --- Schaltflaechen-Leiste (Notion "Buttons") -----------------------------------
  function decode(s) { var d = document.createElement('textarea'); d.innerHTML = s || ''; return d.value; }   // Server-Bereinigung macht & zu &amp;
  var BTN_ACTIONS = { db: T('Neuer Eintrag in Datenbank'), task: T('Neue Aufgabe'), page: T('Seite öffnen') };
  function ButtonsTool(o) {
    var d = o.data || {};
    this.buttons = (d.buttons || []).map(function (b) {
      return { label: decode(b.label), icon: decode(b.icon), action: b.action || '', target: b.target || null, tpl: b.tpl || null, title: decode(b.title), open: b.open || '' };
    });
    if (!this.buttons.length) this.buttons = [{ label: T('Neu'), icon: '➕', action: '', target: null, tpl: null, title: '' }];
  }
  ButtonsTool.toolbox = { title: T('Schaltflächen'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="8" height="10" rx="2"/><rect x="13" y="7" width="8" height="10" rx="2"/></svg>' };
  ButtonsTool.prototype.render = function () { this.w = el('div', 'btnrow'); this.draw(); return this.w; };
  ButtonsTool.prototype.changed = function () { this.draw(); if (!S.loading) { S.dirtyBody = true; schedule(); } };
  ButtonsTool.prototype.draw = function () {
    var self = this, w = this.w, ro_ = roRole(); w.textContent = '';     // W06: Lesen/Kommentieren - nur benutzen, nicht einrichten
    this.buttons.forEach(function (b, i) {
      var g = el('div', 'nbtn-wrap');
      var btn = el('button', 'nbtn'); btn.type = 'button';
      if (b.icon) btn.appendChild(el('span', 'nbtn-ic', b.icon));
      btn.appendChild(el('span', null, b.label || T('Schaltfläche')));
      // Fix27 #11: Lesen/Kommentieren - Anlege-Schaltflaechen ausgegraut mit Hinweis (statt erst nach dem Klick 403)
      var off = ro_ && b.action === 'db';
      if (off) { btn.classList.add('nbtn-off'); btn.setAttribute('aria-disabled', 'true'); btn.title = T('Zum Anlegen brauchst du das Recht „Bearbeiten“.'); }
      btn.addEventListener('click', function () { if (off) { HK.toast(btn.title); return; } runButton(b, function () { if (!roRole()) btnConfig(btn, self, i); }); });
      if (ro_) { g.appendChild(btn); w.appendChild(g); return; }
      var cfg = el('button', 'nbtn-cfg', '⚙'); cfg.type = 'button'; cfg.title = T('Schaltfläche einrichten'); cfg.setAttribute('aria-label', T('Schaltfläche einrichten'));
      cfg.addEventListener('click', function () { btnConfig(cfg, self, i); });
      g.appendChild(btn); g.appendChild(cfg); w.appendChild(g);
    });
    if (ro_) return;
    var add = el('button', 'nbtn-add', '+'); add.type = 'button'; add.title = T('Schaltfläche hinzufügen'); add.setAttribute('aria-label', T('Schaltfläche hinzufügen'));
    add.addEventListener('click', function () { self.buttons.push({ label: T('Neu'), icon: '➕', action: '', target: null, tpl: null, title: '' }); self.changed(); });
    w.appendChild(add);
  };
  ButtonsTool.prototype.save = function () { return { buttons: this.buttons }; };

  function btnConfig(anchor, tool, i) {
    var b = tool.buttons[i];
    HK.openMenu(anchor, function (m) {
      var box = el('div', 'flt-box');
      function field(lbl, node) { var l = el('label', 'cfg-line'); l.appendChild(el('span', 'cfg-lbl', lbl)); l.appendChild(node); box.appendChild(l); return node; }
      function inp(v, ph, max) { var x = el('input', 'flt-val'); x.type = 'text'; x.value = v || ''; x.placeholder = ph || ''; x.maxLength = max || 60; return x; }
      function sel(opts, v) {
        var s = el('select', 'flt-val'); opts.forEach(function (o) { var e = el('option', null, o[1]); e.value = o[0]; s.appendChild(e); }); s.value = v == null ? '' : String(v); return s;
      }
      function draw() {
        box.textContent = '';
        var lab = field(T('Beschriftung'), inp(b.label, T('z. B. Neue Notiz'), 40));
        liveText(lab, function (x) { b.label = x.trim(); tool.changed(); });
        var ic = field(T('Symbol'), inp(b.icon, T('Emoji'), 8));
        liveText(ic, function (x) { b.icon = x.trim(); tool.changed(); });
        var act = field(T('Aktion'), sel([['', T('– wählen –')]].concat(Object.keys(BTN_ACTIONS).map(function (k) { return [k, BTN_ACTIONS[k]]; })), b.action));
        act.addEventListener('change', function () { b.action = act.value; b.target = null; b.tpl = null; tool.changed(); draw(); });
        if (b.action === 'db') {
          var dbs = S.pages.filter(function (p) { return p.kind === 'database'; });
          var t = field(T('Datenbank'), sel([['', dbs.length ? T('– wählen –') : T('keine Datenbank vorhanden')]].concat(dbs.map(function (p) { return [String(p.id), (ti(p.icon) || '🗃️') + ' ' + label(p)]; })), b.target));
          t.addEventListener('change', function () { b.target = +t.value || null; tool.changed(); });
          var tpls = S.pages.filter(function (p) { return p.template; });
          var tp = field(T('Vorlage'), sel([['', T('keine (leere Seite)')]].concat(tpls.map(function (p) { return [String(p.id), (ti(p.icon) || '📄') + ' ' + label(p)]; })), b.tpl));
          tp.addEventListener('change', function () { b.tpl = +tp.value || null; tool.changed(); });
          var op = field(T('Öffnen als'), sel([['', T('Ganze Seite')], ['side', T('Seitenansicht rechts')], ['left', T('Seitenansicht links')], ['center', T('Mittig')]], b.open || ''));
          op.addEventListener('change', function () { b.open = op.value; tool.changed(); });
          var tt = field(T('Titel'), inp(b.title, T('z. B. Tagebuch {datum}'), 80));
          liveText(tt, function (x) { b.title = x.trim(); tool.changed(); });
          box.appendChild(el('div', 'menu-hint', T('{datum} wird beim Klick durch das heutige Datum ersetzt.')));
        } else if (b.action === 'page') {
          var pg = field(T('Seite'), sel([['', T('– wählen –')]].concat(S.pages.map(function (p) { return [String(p.id), (ti(p.icon) || '📄') + ' ' + label(p)]; })), b.target));
          pg.addEventListener('change', function () { b.target = +pg.value || null; tool.changed(); });
          var op2 = field(T('Öffnen als'), sel([['', T('Ganze Seite')], ['side', T('Seitenansicht rechts')], ['left', T('Seitenansicht links')], ['center', T('Mittig')]], b.open || ''));
          op2.addEventListener('change', function () { b.open = op2.value; tool.changed(); });
        } else if (b.action === 'task') {
          var tdbs = S.pages.filter(function (p) { return p.kind === 'database'; });
          var tt2 = field(T('Ziel'), sel([['', T('Aufgaben (Inbox)')]].concat(tdbs.map(function (p) { return [String(p.id), (ti(p.icon) || '🗃️') + ' ' + label(p)]; })), b.target));
          tt2.addEventListener('change', function () { b.target = +tt2.value || null; tool.changed(); });
          box.appendChild(el('div', 'menu-hint', T('Legt eine Saga-Aufgabe an (erscheint auf „Heute“ und in der Aufgabenleiste). Mit einer Datenbank als Ziel: ein neuer Eintrag dort – sie muss eine Aufgabenquelle sein.')));
        }
        var del = el('button', 'menu-item danger', T('Schaltfläche entfernen')); del.type = 'button';
        del.addEventListener('click', function () { HK.closeMenu(); tool.buttons.splice(i, 1); if (!tool.buttons.length) tool.buttons.push({ label: T('Neu'), icon: '➕', action: '' }); tool.changed(); });
        box.appendChild(del);
      }
      draw(); m.appendChild(box);
    });
  }

  function runButton(b, configure) {
    if (b.action === 'db' && b.target) {
      var title = (b.title || '').replace(/\{(datum|date|fecha)\}/g, today.format(new Date()));
      var dup = { parent_id: b.target }; if (title) dup.title = title;
      if (S.cur && S.cur.id) dup.via = S.cur.id;                  // geteilte Seite (auch einer anderen Instanz, negative ID): Server prueft die Schaltflaeche dort (2.5)
      var req = b.tpl ? api('POST', '/api/notes/' + b.tpl + '/duplicate', dup)
                      : api('POST', '/api/notes', { parent_id: b.target, title: title });
      return save().then(function () { return req; }).then(function (d) {
        freshPut(d);
        return loadList().then(function () {
          if (b.open) return openPeek(d.id, { mode: b.open, dbId: b.target, ids: [d.id], refresh: function () { refreshDbViews(b.target); } });
          return openPage(d.id).then(function () { if (!title) $('pg-title').focus(); });
        });
      })
        .catch(function (err) { HK.toast(T('Eintrag nicht angelegt: {err}', { err: err.message })); });
    }
    if (b.action === 'page' && b.target) {
      if (!byId(b.target)) { HK.toast(T('Die Zielseite gibt es nicht mehr.')); return; }
      if (b.open) return openPeek(b.target, { mode: b.open, dbId: (byId(b.target) || {}).parent_id, ids: [b.target], refresh: function () {} });
      return openPage(b.target);
    }
    if (b.action === 'task') {
      openModal(T('Neue Aufgabe'), function (body) {
        var f = el('div', 'task-quick'), inp = el('input', 'flt-val'); inp.type = 'text'; inp.maxLength = 300; inp.placeholder = T('Was ist zu tun?');
        var ok = el('button', 'btn', T('Anlegen')); ok.type = 'button';
        function go() {
          var text = inp.value.trim(); if (!text) return;
          var body2 = { text: text }; if (b.target) body2.src = b.target;      // 2.5 (Paket 7): Ziel = Aufgabenquelle (aeltere Clients: Inbox)
          api('POST', '/api/tasks', body2).then(function () { closeModal(); HK.toast(T('Aufgabe angelegt ✓')); if (b.target) refreshDbViews(b.target); })
            .catch(function (err) { HK.toast(T('Aufgabe nicht angelegt: {err}', { err: err.message })); });
        }
        ok.addEventListener('click', go); inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') go(); });
        f.appendChild(inp); f.appendChild(ok); body.appendChild(f); setTimeout(function () { inp.focus(); }, 0);
      });
      return;
    }
    configure();          // noch nicht eingerichtet -> Einstellungen oeffnen
  }


  // --- Bloecke "Datenbank" (eingebettet) und "Aufgaben" ---------------------------
  // Tastendruecke/Ziehen/Einfuegen in diesen Bloecken gehoeren ihnen - nicht an Editor.js weiterreichen
  // (sonst: Enter in Tabellenzelle = neuer Absatz, Backspace loescht Block, Karte ziehen = Block ziehen)
  // Fix27 #1: Editor.js nimmt "drop" am Holder schon in der Capture-Phase (vor isolate()) und fuegt die gezogenen Daten
  // in das letzte Eingabefeld des Blocks ein (Board-Karte -> Karten-ID im Suchfeld). Karten tragen deshalb einen eigenen
  // Typ statt text/plain; ein Drop dieses Typs geht hier vorab direkt an das Ziel (hkDrop) und nicht an Editor.js.
  var ROW_DRAG = 'application/x-saga-row';
  document.addEventListener('drop', function (e) {
    var dt = e.dataTransfer; if (!dt || Array.prototype.indexOf.call(dt.types || [], ROW_DRAG) < 0) return;
    e.stopPropagation(); e.preventDefault();
    for (var n = e.target; n && n !== document; n = n.parentNode) if (typeof n.hkDrop === 'function') { n.hkDrop(e); return; }
  }, true);
  function isolate(w) {
    ['keydown', 'keyup', 'keypress', 'input', 'paste', 'cut', 'copy', 'dragstart', 'dragover', 'dragenter', 'dragleave', 'drop', 'dragend']
      .forEach(function (ev) { w.addEventListener(ev, function (e) { e.stopPropagation(); }); });
  }
  // hide_title / hide_tabs (2.5): Kopf des Blocks ausblendbar (wie Notion "Datenbanktitel / Ansichts-Reiter anzeigen")
  function DatabaseTool(o) {
    var d = o.data || {};
    this.data = { db: d.db || null, view: d.view || null, views: Array.isArray(d.views) ? d.views : null, hide_title: !!d.hide_title, hide_tabs: !!d.hide_tabs, fresh: !!d.fresh };
  }
  DatabaseTool.toolbox = { title: T('Datenbank'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/></svg>' };
  DatabaseTool.prototype.render = function () { this.w = el('div', 'embed-db'); isolate(this.w); this.draw(); return this.w; };
  DatabaseTool.prototype.mark = function () { if (!S.loading) { S.dirtyBody = true; schedule(); } };
  DatabaseTool.prototype.draw = function () {
    var self = this, w = this.w; w.textContent = '';
    var meta = this.data.db && byId(this.data.db);
    if ((!meta || meta.kind !== 'database') && foreign() && (this.data.db || !canEdit())) {
      w.appendChild(el('div', 'embed-pick owner-only', '🗃️ ' + (this.data.db ? T('Seite ohne Zugriff') : T('Keine Datenbank gewählt'))));
      return;
    }
    if (!meta || meta.kind !== 'database') {
      var pick = el('div', 'embed-pick');
      pick.appendChild(el('span', 'embed-pick-t', this.data.db ? T('Die eingebettete Datenbank gibt es nicht mehr.') : T('🗃️ Datenbank einbetten:')));
      var own = foreign() && S.cur.owner ? S.cur.owner.username : null;      // fremde Seite: nur geteilte Datenbanken desselben Eigentuemers
      var dbs = (own ? S.shared.filter(function (p) { return p.owner && p.owner.username === own; }) : S.pages).filter(function (p) { return p.kind === 'database'; });
      var sel = el('select', 'flt-val'); sel.setAttribute('aria-label', T('Datenbank wählen'));
      var o0 = el('option', null, dbs.length ? T('– bestehende wählen –') : T('noch keine Datenbank')); o0.value = ''; sel.appendChild(o0);
      dbs.forEach(function (p) { var o = el('option', null, (ti(p.icon) || '🗃️') + ' ' + label(p)); o.value = p.id; sel.appendChild(o); });
      sel.addEventListener('change', function () { if (!sel.value) return; self.data.db = +sel.value; self.data.view = null; self.data.views = null; self.data.fresh = true; self.mark(); self.draw(); });
      var nb = el('button', 'btn', T('+ Neue Datenbank hier')); nb.type = 'button';
      nb.addEventListener('click', function () {
        api('POST', '/api/notes', { kind: 'database', title: T('Neue Datenbank'), icon: '🗃️', parent_id: S.cur ? S.cur.id : null, link: false })
          .then(function (d) { return loadList().then(function () { self.data.db = d.id; self.data.fresh = true; self.mark(); self.draw(); }); })
          .catch(function (err) { HK.toast(T('Datenbank nicht angelegt: {err}', { err: err.message })); });
      });
      pick.appendChild(sel); pick.appendChild(nb); w.appendChild(pick); return;
    }
    var box = el('div', 'embed-box'); w.appendChild(box);
    this.inst = makeDbView(box, { embedded: true,
      getView: function () { return self.data.view; },
      setView: function (v) { self.data.view = v; self.mark(); },
      getViews: function () { return self.data.views; },
      isFresh: function () { return !!self.data.fresh; },
      saveViews: function (vs, initial) { self.data.views = JSON.parse(JSON.stringify(vs)); delete self.data.fresh; if (initial) { if (self.quiet) self.quiet(); } else self.mark(); },
      getHead: function () { return { title: !self.data.hide_title, tabs: !self.data.hide_tabs }; },
      setHead: canEdit() ? function (k, on) { self.data[k === 'title' ? 'hide_title' : 'hide_tabs'] = !on; self.mark(); } : null });
    this.inst.load(this.data.db);
  };
  DatabaseTool.prototype.save = function () {
    var o = { db: this.data.db, view: this.data.view, views: this.data.views };
    if (this.data.fresh && !(this.data.views || []).length) o.fresh = true;     // 2686: noch nie geoeffnet -> erste Ansicht mit 10 pro Seite
    if (this.data.hide_title) o.hide_title = true;
    if (this.data.hide_tabs) o.hide_tabs = true;
    return o;
  };

  // --- Diagramme (2.5, Paket 4): eigenes SVG, keine Bibliothek (P4-E2). Der Server liefert fertige Reihen
  // (saga/dbcalc.py chart, Vertrag docs/APP-API.md "Diagramme"); hier wird nur gezeichnet - dieselben Formen wie
  // saga/chartsvg.py (veroeffentlichte Seiten). Achsenwerte wie chartsvg.nice_ticks (Vektoren tests/chart_ticks.json).
  // Design-Runde: viewBox = echte Breite des Containers (ResizeObserver), Schrift damit echte Pixel; Hoehe nach Groesse
  // S/M/L (Widget) bzw. aus der Breite (Ansicht); Palette statt Grau, wenn Optionen keine (verschiedenen) Farben haben.
  var CH_SN = 8, CH_H = { s: 140, m: 220, l: 300 }, chCtx = null, chFont = '';
  function chartTicks(lo, hi, n) {
    n = n || 5;
    if (lo === hi) { hi = lo >= 0 ? lo + 1 : lo; lo = Math.min(0, lo); if (lo === hi) hi = lo + 1; }
    var raw = (hi - lo) / Math.max(1, n), mag = Math.pow(10, Math.floor(Math.log10(raw))), step = 10 * mag;
    [1, 2, 2.5, 5, 10].some(function (m) { if (m * mag >= raw - 1e-12) { step = m * mag; return true; } return false; });
    var a = Math.floor(lo / step + 1e-9) * step, b = Math.ceil(hi / step - 1e-9) * step, out = [];
    for (var x = a; x <= b + step / 2 && out.length < 50; x += step) out.push(Math.round(x * 1e10) / 1e10);
    return out;
  }
  function chartFmt(v, fmt) { return v == null || typeof v !== 'number' || !isFinite(v) ? '–' : fmt === 'pct' ? pctText(v) : fmt === 'eur' ? fEur.format(v) : fNum.format(v); }
  // Achse: kompakte Zahlen (volle Zahl im Tooltip und in der Tabelle)
  var fCmp = null, fCmpE = null;
  function chartAxisFmt(v, fmt) {
    if (fmt === 'pct') return pctText(v);
    try {
      if (!fCmp) { fCmp = new Intl.NumberFormat(window.SAGA_LOCALE, { notation: 'compact', maximumFractionDigits: 1 }); fCmpE = new Intl.NumberFormat(window.SAGA_LOCALE, { style: 'currency', currency: 'EUR', notation: 'compact', minimumFractionDigits: 0, maximumFractionDigits: 1 }); }
      return (fmt === 'eur' ? fCmpE : fCmp).format(v);
    } catch (e) { return chartFmt(v, fmt); }
  }
  // Textbreite in px (Achsenschrift --fs-xs) ueber ein Canvas - das SVG haengt beim Zeichnen evtl. noch nicht im Dokument
  function chartTextW(s) {
    if (!chCtx) {
      try { chCtx = document.createElement('canvas').getContext('2d'); } catch (e) { chCtx = null; }
      // Achsenschrift wie .ch-t (--fs-xs der Seite) - am Handy ist sie groesser als 0.72 x Grundschrift (N9)
      var pr = document.createElement('span'), host = document.querySelector('.page-body') || document.body || document.documentElement, fz = 0, ff = '';
      pr.style.cssText = 'position:absolute;visibility:hidden;font-size:var(--fs-xs)'; pr.textContent = '0';
      try { host.appendChild(pr); var pcs = getComputedStyle(pr); fz = parseFloat(pcs.fontSize); ff = pcs.fontFamily; pr.remove(); } catch (e) { fz = 0; }
      if (!fz) fz = (parseFloat(getComputedStyle(document.documentElement).fontSize) || 16) * 0.72;
      chFont = fz + 'px ' + (ff || getComputedStyle(document.body || document.documentElement).fontFamily || 'sans-serif');
    }
    if (!chCtx) return String(s).length * 6.5;
    chCtx.font = chFont; return chCtx.measureText(String(s)).width;
  }
  function chartFit(s, w) {                                  // auf Breite w kuerzen (mit …)
    s = String(s || ''); if (chartTextW(s) <= w) return s;
    var lo = 0, hi = s.length;
    while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (chartTextW(s.slice(0, mid) + '…') <= w) lo = mid; else hi = mid - 1; }
    return lo ? s.slice(0, lo) + '…' : '';
  }
  function chartCatLabel(res, c) {
    if (res.x_kind === 'date' && c.start && c.key !== '__other__') {
      var q = c.start.split('-'), d = new Date(+q[0], +q[1] - 1, +q[2]), b = res.bucket || 'month';
      try {
        if (b === 'year') return String(d.getFullYear());
        if (b === 'quarter') return 'Q' + (Math.floor(d.getMonth() / 3) + 1) + ' ' + d.getFullYear();
        if (b === 'month') return new Intl.DateTimeFormat(window.SAGA_LOCALE, { month: 'short', year: '2-digit' }).format(d);
        return new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: 'numeric', month: 'short' }).format(d);
      } catch (e) { return c.label || ''; }
    }
    return c.label || '';
  }
  // Farbklassen: "gray"/leer = keine Farbe. Optionsfarben nur, wenn >= 2 verschiedene echte vorkommen, sonst Palette
  // ch-s0..7 (bzw. eine Farbe bei einer Reihe ohne Optionsfarben: ch-one = Widget-Farbe). "Andere"/"Leer" immer neutral.
  function chartColors(list, one) {
    var neutral = function (x) { return x.key === '__other__' || x.key === null; };
    var real = {}; list.forEach(function (x) { if (!neutral(x) && x.color && x.color !== 'gray') real[x.color] = 1; });
    var useOpt = Object.keys(real).length >= 2, k = 0;
    return list.map(function (x) {
      if (neutral(x)) return 'ch-other';
      if (useOpt) return 'ch-c-' + (x.color && x.color !== 'gray' ? x.color : 'gray');
      return one ? 'ch-one' : 'ch-s' + (k++ % CH_SN);
    });
  }
  // res: Ergebnis des Servers; opts: {title, onCat(i), size ('s'|'m'|'l', nur Widget), ctx (Kontextzeile), accent}
  // -> Element (div.chart: Kontextzeile, Zeichnung, Legende, Tabelle in <details>)
  function chartSvg(res, opts) {
    opts = opts || {};
    var NS = 'http://www.w3.org/2000/svg', box = el('div', 'chart' + (opts.accent ? ' ch-acc' : '')), svg = null;
    function n(tag, attrs, parent, txt) {
      var e = document.createElementNS(NS, tag); Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
      if (txt != null) e.textContent = txt; (parent || svg).appendChild(e); return e;
    }
    if (!res || !res.type) return box;
    var fmt = res.fmt, cats = res.cats || [], series = res.series || [];
    if (opts.ctx) { var hd0 = el('div', 'ch-head'); hd0.appendChild(el('span', 'ch-ctx', opts.ctx)); box.appendChild(hd0); }
    if (res.type === 'number') {
      var nv = box.appendChild(el('div', 'wg-v ch-num', chartFmt(res.total, fmt))); nv.title = nv.textContent;
      if (window.ResizeObserver) {
        var seen0 = false, ro0 = new ResizeObserver(function () {
          if (!box.isConnected) { if (seen0) ro0.disconnect(); return; }      // Seite gewechselt: Beobachter loesen
          seen0 = true; var w = box.clientWidth; if (w > 0) box.classList.toggle('ch-tiny', w < 200);
        });
        ro0.observe(box);
      }
      if (typeof res.goal === 'number') box.appendChild(el('div', 'wg-sub', T('Ziel: {wert}', { wert: chartFmt(res.goal, fmt) })));
      return box;
    }
    if (!cats.length || !series.length) { box.appendChild(el('div', 'wg-note', T('Keine Einträge.'))); return box; }
    var labels = cats.map(function (c) { return chartCatLabel(res, c); });
    var round = res.type === 'pie' || res.type === 'donut', multi = series.length > 1 && !round;
    var catCls = chartColors(cats, !round && !multi), serCls = chartColors(series, false);
    var plot = el('div', 'ch-plot'), tipBox = el('div', 'ch-tip'), legend = el('ul', 'ch-legend'), sizeTotal = el('div', 'wg-v ch-num');
    tipBox.setAttribute('aria-hidden', 'true');
    box.appendChild(plot); box.appendChild(legend);
    if (res.other) box.appendChild(el('div', 'wg-sub ch-note', T('„Andere“ fasst {n} weitere zusammen.', { n: res.other })));
    if (res.truncated) box.appendChild(el('div', 'wg-sub ch-note', T('Gekürzt – nur die ersten Werte werden gezeigt.')));
    // Werte als Tabelle (in schmalen Karten als kleiner Knopf oben rechts, siehe paint)
    var det = el('details', 'ch-tab'), sm = el('summary', null), tb = el('table', 'db-table'), hr = el('tr');
    sm.appendChild(el('span', 'ch-tab-ic')).setAttribute('aria-hidden', 'true'); sm.appendChild(el('span', 'ch-tab-l', T('Werte als Tabelle')));
    det.appendChild(sm); hr.appendChild(el('th', null, ''));
    series.forEach(function (s) { hr.appendChild(el('th', null, series.length > 1 ? (s.label || '') : T('Wert'))); });
    var th = el('thead'); th.appendChild(hr); tb.appendChild(th); var tbd = el('tbody'); tb.appendChild(tbd);
    cats.forEach(function (c, i) { var tr = el('tr'); tr.appendChild(el('th', null, labels[i])); series.forEach(function (s) { tr.appendChild(el('td', null, chartFmt(s.values[i], fmt))); }); tbd.appendChild(tr); });
    det.appendChild(tb); box.appendChild(det);

    // Tooltip: eigenes Kaestchen (Name + volle Zahl), Maus und Tastatur
    function mark(e, i, name, val, cls) {
      e.setAttribute('data-tl', name); e.setAttribute('data-tv', val);
      if (cls) e.setAttribute('data-tc', cls);
      if (!opts.onCat) return;
      e.setAttribute('tabindex', '0'); e.setAttribute('role', 'button'); e.setAttribute('aria-label', name + ': ' + val); e.classList.add('ch-hit');
      e.addEventListener('click', function () { opts.onCat(i); });
      e.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); opts.onCat(i); } });
    }
    function showTip(t, x, y) {
      tipBox.textContent = '';
      var hd = el('div', 'ch-tip-h'); hd.appendChild(el('i', 'ch-sw ' + (t.getAttribute('data-tc') || ''))); hd.appendChild(el('span', null, t.getAttribute('data-tl')));
      tipBox.appendChild(hd); tipBox.appendChild(el('div', 'ch-tip-v', t.getAttribute('data-tv')));
      tipBox.classList.add('on');
      var pw = plot.clientWidth, tw = tipBox.offsetWidth, th2 = tipBox.offsetHeight;
      var lx = Math.max(0, Math.min(pw - tw, x - tw / 2)), ly = y - th2 - 10; if (ly < 0) ly = y + 14;
      tipBox.style.left = lx + 'px'; tipBox.style.top = ly + 'px';
    }
    function hideTip() { tipBox.classList.remove('on'); }
    plot.addEventListener('pointermove', function (ev) {
      var t = ev.target && ev.target.closest ? ev.target.closest('[data-tl]') : null;
      if (!t) { hideTip(); return; }
      var r = plot.getBoundingClientRect(); showTip(t, ev.clientX - r.left, ev.clientY - r.top);
    });
    plot.addEventListener('pointerleave', hideTip);
    plot.addEventListener('focusin', function (ev) {
      var t = ev.target && ev.target.closest ? ev.target.closest('[data-tl]') : null; if (!t) return;
      var r = plot.getBoundingClientRect(), b = t.getBoundingClientRect(); showTip(t, b.left - r.left + b.width / 2, b.top - r.top);
    });
    plot.addEventListener('focusout', hideTip);

    function legendList(items, max) {       // items: [cls, name, wert|null]
      legend.textContent = '';
      items.slice(0, items.length > max ? max - 1 : max).forEach(function (it) {
        var li = el('li', 'ch-li'); li.appendChild(el('i', 'ch-sw ' + it[0]));
        var nm = el('span', 'ch-ln', it[1]); nm.title = it[1]; li.appendChild(nm);
        if (it[2] != null) li.appendChild(el('span', 'ch-lv', it[2]));
        legend.appendChild(li);
      });
      if (items.length > max) legend.appendChild(el('li', 'ch-li ch-more', T('+ {n} weitere', { n: items.length - max + 1 })));
    }

    function paint(W) {
      plot.textContent = ''; legend.textContent = ''; plot.appendChild(tipBox); hideTip();
      var narrow = W < 260, tiny = W < 180, H;
      if (opts.size) H = Math.round(Math.min(CH_H[opts.size] || CH_H.m, Math.max(120, W * 0.8)));
      else H = Math.round(Math.max(160, Math.min(W * 0.55, 300)));
      box.classList.toggle('ch-narrow', W < 360); box.classList.toggle('ch-tiny', tiny);
      det.classList.toggle('ch-tab-btn', W < 360);
      if (W < 360) { sm.setAttribute('aria-label', T('Werte als Tabelle')); sm.title = T('Werte als Tabelle'); } else { sm.removeAttribute('aria-label'); sm.removeAttribute('title'); }
      if (sizeTotal.parentNode) sizeTotal.parentNode.removeChild(sizeTotal);
      svg = document.createElementNS(NS, 'svg'); svg.setAttribute('class', 'ch-svg' + (round ? ' ch-round' : ''));
      svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', opts.title || T('Diagramm##Chart'));
      plot.insertBefore(svg, tipBox);
      if (round) {
        var beside = W >= 300, D = Math.round(beside ? Math.min(H, W * 0.45) : Math.min(H, W, 220));
        plot.classList.toggle('ch-beside', beside);
        box.classList.toggle('ch-pie-beside', beside);
        svg.setAttribute('viewBox', '0 0 ' + D + ' ' + D); svg.setAttribute('width', D); svg.setAttribute('height', D);
        var vals = (series[0].values || []).map(function (v) { return typeof v === 'number' && v > 0 ? v : 0; });
        var tot = vals.reduce(function (a, b) { return a + b; }, 0), cx = D / 2, cy = D / 2, r = D / 2 - 2, ri = res.type === 'donut' ? r * 0.62 : 0, a0 = -Math.PI / 2;
        var segs = cats.filter(function (c, i) { return vals[i] > 0; }).length, gapA = segs > 1 ? Math.min(0.02, 1.2 / r) : 0;
        cats.forEach(function (c, i) {
          var v = vals[i]; if (!tot || !v) return;
          var a1 = v >= tot ? a0 + 2 * Math.PI - 1e-4 : a0 + v / tot * 2 * Math.PI, s0 = a0 + gapA / 2, s1 = Math.max(s0 + 1e-4, a1 - gapA / 2), big = s1 - s0 > Math.PI ? 1 : 0;
          var P = function (rr, a) { return (cx + rr * Math.cos(a)).toFixed(1) + ',' + (cy + rr * Math.sin(a)).toFixed(1); };
          var d = 'M' + P(r, s0) + ' A' + r.toFixed(1) + ',' + r.toFixed(1) + ' 0 ' + big + ' 1 ' + P(r, s1) + (ri ? ' L' + P(ri, s1) + ' A' + ri.toFixed(1) + ',' + ri.toFixed(1) + ' 0 ' + big + ' 0 ' + P(ri, s0) + 'Z' : ' L' + cx + ',' + cy + 'Z');
          var pth = n('path', { d: d, 'class': 'ch-f ch-seg ' + catCls[i] });
          mark(pth, i, labels[i], chartFmt(v, fmt) + ' · ' + pctText(v / tot * 100), catCls[i]);
          a0 = a1;
        });
        if (ri) {
          var tv = chartFmt(res.total, fmt), fs = Math.max(12, Math.min(26, ri * 0.42, (ri * 1.7) / Math.max(3, tv.length) * 1.6));
          n('text', { 'class': 'ch-big', x: cx, y: (cy + fs * 0.2).toFixed(1), 'text-anchor': 'middle', 'font-size': fs.toFixed(1) }, null, tv);
          if (ri > 34) n('text', { 'class': 'ch-cap', x: cx, y: (cy + fs * 0.2 + 15).toFixed(1), 'text-anchor': 'middle' }, null, opts.cap || T('Gesamt'));
        }
        plot.appendChild(legend);
        legendList(cats.map(function (c, i) { return [catCls[i], labels[i], chartFmt(vals[i], fmt)]; }), beside ? Math.max(3, Math.floor(D / 24)) : (tiny ? 4 : 6));
        return;
      }
      plot.classList.remove('ch-beside'); box.classList.remove('ch-pie-beside'); box.insertBefore(legend, plot.nextSibling);
      var stack = !!res.stack && multi, allv = [], horiz = res.type === 'hbar';
      if (stack) cats.forEach(function (c, i) {
        var pos = 0, neg = 0; series.forEach(function (s) { var v = s.values[i]; if (typeof v === 'number') { if (v >= 0) pos += v; else neg += v; } }); allv.push(pos, neg);
      });
      else series.forEach(function (s) { (s.values || []).forEach(function (v) { if (typeof v === 'number') allv.push(v); }); });
      if (typeof res.goal === 'number' && !tiny) allv.push(res.goal);
      var ticks = chartTicks(Math.min.apply(null, allv.concat([0])), Math.max.apply(null, allv.concat([0])), narrow ? 3 : (H < 180 ? 4 : 5)), lo = ticks[0], hi = ticks[ticks.length - 1];
      var tlab = ticks.map(function (tk) { return chartAxisFmt(tk, fmt); }), N = cats.length;
      var PL, PR = 8, PT = 8, PB = 20;
      if (tiny) {                                              // kompakt: Gesamtwert und Balken ohne Achsen
        PL = 2; PR = 2; PT = 4; PB = 2; H = Math.round(Math.min(H, 72));
        sizeTotal.textContent = chartFmt(res.total, fmt); box.insertBefore(sizeTotal, plot);
      } else if (horiz) {
        var lw = Math.max.apply(null, labels.map(chartTextW).concat([0]));
        PL = Math.ceil(Math.min(W * 0.4, lw + 11)); PR = Math.round(Math.max(8, chartTextW(tlab[tlab.length - 1]) / 2 + 2));
      } else {
        PL = Math.round(Math.min(W * 0.4, Math.max.apply(null, tlab.map(chartTextW)) + 10));
      }
      // Ziellinie: Beschriftung nie ueber Balken/Linie - quer: ueber der Zeichenflaeche an der Linie; senkrecht: rechts neben
      // der Linie (eigener Rand), in schmalen Karten als Legenden-Eintrag
      var gl = typeof res.goal === 'number' && !tiny ? T('Ziel##Goal') + ' ' + chartAxisFmt(res.goal, fmt) : '', glSide = !!gl && !horiz && W >= 300;
      if (gl && horiz) PT = 18;
      if (glSide) PR = Math.round(chartTextW(gl) + 12);
      svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H); svg.setAttribute('width', W); svg.setAttribute('height', H);
      var pw = W - PL - PR, ph = H - PT - PB;
      var vpos = horiz ? function (v) { return PL + (v - lo) / (hi - lo) * pw; } : function (v) { return PT + ph - (v - lo) / (hi - lo) * ph; };
      if (!tiny) {
        ticks.forEach(function (tk, j) {
          var p = vpos(tk), base = tk === 0 ? ' ch-g0' : '';
          if (horiz) { n('line', { 'class': 'ch-g' + base, x1: p.toFixed(1), y1: PT, x2: p.toFixed(1), y2: PT + ph }); n('text', { 'class': 'ch-t', x: p.toFixed(1), y: H - 5, 'text-anchor': 'middle' }, null, tlab[j]); }
          else { n('line', { 'class': 'ch-g' + base, x1: PL, y1: p.toFixed(1), x2: PL + pw, y2: p.toFixed(1) }); n('text', { 'class': 'ch-t', x: PL - 6, y: (p + 4).toFixed(1), 'text-anchor': 'end' }, null, tlab[j]); }
        });
      }
      var band = (horiz ? ph : pw) / N, every = 1;
      if (!tiny) {
        if (horiz) every = Math.max(1, Math.ceil(14 / band));
        else {
          // nach gemessener Breite der gezeigten Nachbarn (gekuerzt hoechstens 90 px), nicht nach dem laengsten Label (N9)
          var tw = labels.map(function (l) { return Math.min(chartTextW(l), 90); });
          var fits = function (e) { for (var i = 0; i + e < N; i += e) if (band * e < (tw[i] + tw[i + e]) / 2 + 6) return false; return true; };
          while (every < N && !fits(every)) every++;
        }
        cats.forEach(function (c, i) {
          if (i % every) return;
          var m = (horiz ? PT : PL) + band * (i + 0.5);
          if (horiz) n('text', { 'class': 'ch-t', x: PL - 6, y: (m + 4).toFixed(1), 'text-anchor': 'end' }, null, chartFit(labels[i], PL - 9));      // +1 px gegen Rundung: kurze Namen nicht kuerzen ("Anna" -> "An…")
          else n('text', { 'class': 'ch-t', x: m.toFixed(1), y: H - 5, 'text-anchor': 'middle' }, null, chartFit(labels[i], band * every - 6));
        });
      }
      if (res.type === 'bar' || res.type === 'hbar' || (tiny && res.type !== 'line' && res.type !== 'area')) {
        var k = stack ? 1 : series.length, inner = band * (N > 1 ? 0.72 : 0.5), bw = inner / k, gap = k > 1 ? Math.min(2, bw * 0.15) : 0, base = vpos(0), accP = cats.map(function () { return 0; }), accN = accP.slice();
        var rr = stack ? Math.min(2, (bw - gap) / 4) : Math.min(4, (bw - gap) / 3);
        series.forEach(function (s, si) {
          (s.values || []).forEach(function (v, i) {
            if (typeof v !== 'number') return;
            var p0, p1, off;
            if (stack) { var a = v >= 0 ? accP[i] : accN[i], b = a + v; if (v >= 0) accP[i] = b; else accN[i] = b; p0 = vpos(a); p1 = vpos(b); off = (band - inner) / 2; }
            else { p0 = base; p1 = vpos(v); off = (band - inner) / 2 + si * bw; }
            var st = (horiz ? PT : PL) + band * i + off, col = multi ? serCls[si] : catCls[i], w = Math.max(1, bw - gap), len = Math.abs(p1 - p0);
            var rc = horiz ? n('rect', { 'class': 'ch-f ' + col + (stack ? ' ch-seg' : ''), x: Math.min(p0, p1).toFixed(1), y: st.toFixed(1), width: len.toFixed(1), height: w.toFixed(1), rx: Math.min(rr, len / 2).toFixed(1) })
              : n('rect', { 'class': 'ch-f ' + col + (stack ? ' ch-seg' : ''), x: st.toFixed(1), y: Math.min(p0, p1).toFixed(1), width: w.toFixed(1), height: len.toFixed(1), rx: Math.min(rr, len / 2).toFixed(1) });
            mark(rc, i, labels[i] + (multi && s.label ? ' · ' + s.label : ''), chartFmt(v, fmt), col);
          });
        });
      } else {
        // Linie/Flaeche; gestapelte Flaeche: kumulierte Grundlinie je Kategorie (oberste Kurve = Summe)
        var cum = cats.map(function () { return 0; }), cumN = cum.slice(), dots = N <= 24 && band >= 12 && !tiny;
        var layers = series.map(function (s, si) {
          var pts = [];
          (s.values || []).forEach(function (v, i) {
            if (stack) {
              var vv = typeof v === 'number' ? v : 0, acc = vv < 0 ? cumN : cum, b0 = acc[i]; acc[i] += vv;
              pts.push([PL + band * (i + 0.5), vpos(acc[i]), i, v, acc[i], vpos(b0)]);
            }
            else if (typeof v === 'number') pts.push([PL + band * (i + 0.5), vpos(v), i, v, v, vpos(Math.max(lo, 0))]);
          });
          return { s: s, si: si, pts: pts };
        });
        var path = function (pts, yi) { return pts.map(function (q, j) { return (j ? 'L' : 'M') + q[0].toFixed(1) + ',' + q[yi].toFixed(1); }).join(' '); };
        if (res.type === 'area') layers.forEach(function (L) {
          if (!L.pts.length) return;
          var back = L.pts.slice().reverse().map(function (q) { return 'L' + q[0].toFixed(1) + ',' + q[5].toFixed(1); }).join(' ');
          n('path', { 'class': 'ch-a ' + (multi ? serCls[L.si] : 'ch-one'), d: path(L.pts, 1) + ' ' + back + 'Z' });
        });
        layers.forEach(function (L) {
          if (!L.pts.length) return;
          var col = multi ? serCls[L.si] : 'ch-one';
          n('path', { 'class': 'ch-l ' + col, d: path(L.pts, 1) });
          if (!tiny) L.pts.forEach(function (q) {
            var cc = n('circle', { 'class': 'ch-f ch-dot ' + col + (dots ? '' : ' ch-dot-h'), cx: q[0].toFixed(1), cy: q[1].toFixed(1), r: dots ? 3 : 5, 'data-top': q[4] });
            mark(cc, q[2], labels[q[2]] + (L.s.label ? ' · ' + L.s.label : ''), chartFmt(q[3], fmt) + (stack ? ' (' + T('Gesamt') + ' ' + chartFmt(q[4], fmt) + ')' : ''), col);
          });
        });
      }
      if (gl) {
        var g = vpos(res.goal);
        n('line', horiz ? { 'class': 'ch-goal', x1: g.toFixed(1), y1: PT, x2: g.toFixed(1), y2: PT + ph } : { 'class': 'ch-goal', x1: PL, y1: g.toFixed(1), x2: PL + pw, y2: g.toFixed(1) });
        if (horiz) {
          var gw = chartTextW(gl), gx = Math.max(PL + gw / 2, Math.min(W - gw / 2 - 1, g));
          n('text', { 'class': 'ch-t ch-goal-t', x: gx.toFixed(1), y: PT - 6, 'text-anchor': 'middle' }, null, gl);
        } else if (glSide) n('text', { 'class': 'ch-t ch-goal-t', x: PL + pw + 6, y: (g + 4).toFixed(1), 'text-anchor': 'start' }, null, gl);
      }
      var lg = multi ? series.map(function (s, si) { return [serCls[si], s.label || '', null]; }) : [];
      if (gl && !horiz && !glSide) lg.push(['ch-sw-goal', gl, null]);
      if (lg.length) legendList(lg, narrow ? 4 : 10);
    }
    var lastW = 0, tmr = null, ro = null, seen = false;
    function measure() {
      if (!box.isConnected) { if (seen && ro) { ro.disconnect(); ro = null; } return; }   // Element weg (Seitenwechsel): Beobachter loesen
      seen = true;
      var w = Math.round(box.clientWidth); if (w > 0 && Math.abs(w - lastW) >= 2) { lastW = w; paint(w); }
    }
    paint(opts.width || 640); lastW = 0;
    if (window.ResizeObserver) {
      ro = new ResizeObserver(function () {
        if (!lastW) { measure(); return; }                      // erstes Mal sofort (kein Flackern), danach entprellt
        clearTimeout(tmr); tmr = setTimeout(measure, 80);
      });
      ro.observe(box);
    }
    return box;
  }
  // Einstellungen eines Diagramms (Ansicht und Widget teilen sie): fill(rowFn, spec, props, commit)
  var CH_TYPES = [['bar', T('Balken')], ['hbar', T('Balken quer')], ['line', T('Linie')], ['area', T('Fläche')], ['pie', T('Kreis')], ['donut', T('Ring')], ['number', T('Zahl')]];
  var CH_AGGS = [['count', T('Anzahl')], ['sum', T('Summe')], ['avg', T('Durchschnitt')], ['min', T('Min')], ['max', T('Max')], ['pct_checked', T('% angehakt')]];
  // Kontextzeile ueber dem Diagramm ("Summe Betrag nach Kategorie · 4 Eintraege"); Namen nur, wenn das Schema da ist
  function chartAggLabel(spec) { var a = CH_AGGS.filter(function (x) { return x[0] === ((spec && spec.agg) || 'count'); })[0]; return a ? a[1] : ''; }
  function chartCtx(spec, res, props) {
    if (!spec || !res) return '';
    var nm = function (id) { if (id === 'title') return T('Name'); var p = (props || []).filter(function (x) { return x.id === id; })[0]; return p ? (p.name || '') : ''; };
    // Namen kommen vom Server (x_name/y_name), das Schema ist im Widget erst nach dem Einrichten-Dialog geladen
    var head = chartAggLabel(spec), yn = spec.agg !== 'count' && spec.y ? (nm(spec.y) || res.y_name || '') : '',
      xn = spec.x && res.type !== 'number' ? (nm(spec.x) || res.x_name || '') : '';
    if (yn) head += ' ' + yn;
    if (xn) head = T('{wert} nach {x}', { wert: head, x: xn });
    return typeof res.rows === 'number' ? head + ' · ' + T('{n} {n:Eintrag|Einträge}', { n: res.rows }) : head;
  }
  function chartAxisOk(p) {
    if (!p) return false;
    var t = p.type, rt = (t === 'formula' || t === 'rollup') ? p.rtype : null;
    // person: je Person (Anzeigename vom Server); Datei-Spalten lassen sich nicht gruppieren (Server: bad_cfg)
    return ['select', 'multi_select', 'date', 'created', 'edited', 'checkbox', 'number', 'calc', 'text', 'url', 'relation', 'person'].indexOf(t) >= 0
      || ['number', 'text', 'checkbox', 'date', 'list'].indexOf(rt) >= 0;
  }
  function chartIsDate(p) { return !!p && (p.type === 'date' || p.type === 'created' || p.type === 'edited' || ((p.type === 'formula' || p.type === 'rollup') && p.rtype === 'date')); }
  function chartSpecRows(row, sel, spec, props, titleLabel, commit) {
    function set(k, v) { if (v === '' || v == null || v === false) delete spec[k]; else spec[k] = v; commit(); }
    var byId = function (id) { return props.find(function (p) { return p.id === id; }); };
    sel(T('Diagrammart'), CH_TYPES, spec.type || 'bar', function (v) { spec.type = v; if (v === 'pie' || v === 'donut' || v === 'number') { delete spec.series; delete spec.stack; } if (v !== 'line' && v !== 'area') delete spec.cumulative; commit(true); });
    if (spec.type !== 'number') {
      var axes = [['title', titleLabel]].concat(props.filter(chartAxisOk).map(function (p) { return [p.id, p.name || p.id]; }));
      sel(T('Gruppieren nach'), [['', T('– wählen –')]].concat(axes), spec.x || '', function (v) { spec.x = v; delete spec.bucket; delete spec.status; commit(true); });
      var xp = byId(spec.x);
      if (chartIsDate(xp)) sel(T('Zeitraum je Wert'), [['day', T('Tag')], ['week', T('Woche')], ['month', T('Monat')], ['quarter', T('Quartal')], ['year', T('Jahr')]], spec.bucket || 'month', function (v) { set('bucket', v); });
      if (xp && xp.type === 'select' && xp.status) row(T('Nach Status-Gruppe'), 'checkbox', !!spec.status, function (v) { set('status', v); });
    }
    sel(T('Rechenart'), CH_AGGS, spec.agg || 'count', function (v) { spec.agg = v; delete spec.y; if (v === 'pct_checked') spec.fmt = 'pct'; commit(true); });
    if (spec.agg && spec.agg !== 'count') {
      var ys = props.filter(function (p) { return spec.agg === 'pct_checked' ? p.type === 'checkbox' : (p.type === 'number' || p.type === 'calc' || ((p.type === 'formula' || p.type === 'rollup') && p.rtype === 'number')); });
      sel(T('Eigenschaft'), [['', T('– wählen –')]].concat(ys.map(function (p) { return [p.id, p.name || p.id]; })), spec.y || '', function (v) { set('y', v); });
    }
    if (['bar', 'hbar', 'line', 'area'].indexOf(spec.type || 'bar') >= 0) {
      var ss = props.filter(function (p) { return chartAxisOk(p) && p.id !== spec.x && !chartIsDate(p); }).map(function (p) { return [p.id, p.name || p.id]; });
      sel(T('Reihen nach'), [['', T('keine')]].concat(ss), spec.series || '', function (v) { if (!v) delete spec.stack; set('series', v); });
      if (spec.series && spec.type !== 'line') row(T('Gestapelt'), 'checkbox', !!spec.stack, function (v) { set('stack', v); });
      if (spec.type === 'line' || spec.type === 'area') row(T('Aufsummiert'), 'checkbox', !!spec.cumulative, function (v) { set('cumulative', v); });
    }
    if (spec.type !== 'number') {
      sel(T('Sortierung'), [['x', T('Natürlich')], ['y_desc', T('Größter Wert zuerst')], ['y_asc', T('Kleinster Wert zuerst')]], spec.sort || 'x', function (v) { set('sort', v === 'x' ? '' : v); });
      row(T('Höchstens Gruppen'), 'number', spec.limit || '', function (v) { set('limit', +v >= 3 ? Math.min(50, Math.round(+v)) : ''); }, { min: '3', max: '50', placeholder: '20' });
      row(T('Leere Werte zeigen'), 'checkbox', spec.empty === 'show', function (v) { set('empty', v ? 'show' : ''); });
    }
    if (spec.agg !== 'pct_checked') sel(T('Format'), [['num', T('Zahl')], ['pct', T('Prozent')], ['eur', T('Euro')]], spec.fmt || 'num', function (v) { set('fmt', v === 'num' ? '' : v); });
    row(T('Ziellinie (optional)'), 'number', spec.goal == null ? '' : spec.goal, function (v) { set('goal', v !== '' && isFinite(+v) ? +v : ''); }, { step: 'any' });
  }

  // --- Block "Widget" (2.5, Etappe 1): Uhr, Countdown, Fortschritt, Kennzahl, Zitat ---------------------------------
  // Vertrag: docs/APP-API.md "Widgets in Seiten". Uhr und Countdown rechnet der Browser; Fortschritt aus einer Datenbank,
  // Kennzahl und Zitat rechnet der Server mit den Rechten des Betrachters (GET /api/notes/{id}/widgets, alle 60 s,
  // solange die Seite sichtbar ist). Einrichten: Klick auf das Widget (Bearbeiten/Eigentuemer) -> Panel mit Vorschau.
  // 2.5 Paket 4 (Etappe 2): Wetter, Gewohnheiten, Anstehendes, Diagramm (Server rechnet, W.data; docs/APP-API.md)
  // subpages (2.5): direkte Unterseiten als Liste oder Galerie - immer mit den Rechten des Betrachters vom Server (W.data)
  var WG_KINDS = ['clock', 'countdown', 'progress', 'metric', 'quote', 'weather', 'habit', 'upcoming', 'chart', 'reading', 'subpages'];
  var WG_KINDS2 = ['weather', 'habit', 'upcoming', 'chart', 'reading', 'subpages'];      // reading (2.5): BookOrbit, static/bookorbit.js
  var WG_NAMES = { clock: T('Uhr'), countdown: T('Countdown'), progress: T('Fortschritt'), metric: T('Kennzahl'), quote: T('Zitat'),
    weather: T('Wetter'), habit: T('Gewohnheiten'), upcoming: T('Anstehendes'), chart: T('Diagramm##Chart'), reading: T('Lesen##BookOrbit'), subpages: T('Unterseiten') };
  var WG_IC = { clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', countdown: '<path d="M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9"/>',
    progress: '<rect x="3" y="9" width="18" height="6" rx="3"/><path d="M6 12h7"/>', metric: '<path d="M4 19V9M10 19V5M16 19v-7M22 19H2"/>',
    quote: '<path d="M7 7h4v4c0 3-2 5-4 5M14 7h4v4c0 3-2 5-4 5"/>',
    weather: '<circle cx="9" cy="9" r="3.5"/><path d="M9 2v1.5M2 9h1.5M4 4l1 1M14 4l-1 1M8 20h9a3.5 3.5 0 0 0 0-7 5 5 0 0 0-9.6 1.6A2.8 2.8 0 0 0 8 20z"/>',
    habit: '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4M8.5 14.5l2 2 4-4"/>',
    upcoming: '<path d="M4 6h16M4 12h10M4 18h7"/><circle cx="18" cy="17" r="3"/><path d="M18 15.5V17l1 .8"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M2 20h20"/>',
    reading: '<path d="M5 5.5A2.5 2.5 0 0 1 7.5 3H19v14H7.5A2.5 2.5 0 0 0 5 19.5z"/><path d="M5 19.5A2.5 2.5 0 0 0 7.5 22H19v-5M9 7h6"/>',
    subpages: '<rect x="3" y="3" width="7.5" height="9" rx="1.5"/><rect x="13.5" y="3" width="7.5" height="9" rx="1.5"/><path d="M3 16h7.5M3 20h5.5M13.5 16H21M13.5 20H19"/>' };
  var WG_ERR = { no_access: T('Kein Zugriff auf die Datenquelle'), gone: T('Die Datenquelle gibt es nicht mehr'),
    bad_cfg: T('Widget noch nicht fertig eingerichtet'), too_big: T('Zu viele Einträge für ein Widget'),
    disabled: T('Wetter ist auf diesem Server ausgeschaltet'), unavailable: T('Wetterdaten gerade nicht erreichbar') };
  var WG = new Set();                                    // sichtbare Widget-Bloecke (Werte nachladen)
  function wgIcon(k) { return '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + (WG_IC[k] || WG_IC.metric) + '</svg>'; }
  function wgServer(d) { var c = (d && d.cfg) || {}; return !!d && (d.kind === 'metric' || d.kind === 'quote' || WG_KINDS2.indexOf(d.kind) >= 0 || (d.kind === 'progress' && (c.src === 'db' || c.src === 'tasks'))); }
  function wgDefaults(kind) {
    return { clock: { tz: '', h24: true, sec: false, analog: false }, countdown: { date: '', time: '', dir: 'until', unit: 'days' },
      progress: { src: 'fixed', value: 0, max: 100 }, metric: { db: null, view: '', agg: 'count', prop: '', fmt: 'num' },
      quote: { src: 'fixed', items: [], pick: 'daily' }, weather: { place: '', lat: null, lon: null, units: 'metric', days: 5 },
      habit: { db: null, view: '', date: '', habits: [], range: 7 }, upcoming: { days: 7, cal: true, tasks: true, overdue: true, dbs: [], limit: 10 },
      chart: { db: null, view: '', type: 'bar', x: '', agg: 'count', y: '', sort: 'x', fmt: 'num' }, reading: { show: 'current', limit: 3 },
      subpages: { view: 'list', image: 'cover' } }[kind] || {};
  }
  // Diagramm-cfg in die Form bringen, die der Server speichert (saga/dbcalc.py clean_chart_spec + db/view aus
  // saga/page_widgets.py _clean_cfg): Stufe 1 bereinigt der Server beim Speichern still, live lehnt er jede Abweichung als
  // "sanitize" ab (Panel loescht z. B. y bei Rechenart Anzahl, sort "x", setzt prop) - Bugs-DB 2361. In place; Felder, die
  // der Server nicht kennt, fallen wie dort weg.
  var WG_CHART_KEYS = ['type', 'x', 'agg', 'y', 'sort', 'fmt', 'bucket', 'status', 'series', 'limit', 'cumulative', 'stack', 'empty', 'goal', 'order', 'db', 'view'];
  var WG_CHART_PID = /^(?:[a-z0-9_]{1,24}|title)$/;
  function wgCp(v, n) { return Array.from(v).slice(0, n).join(''); }          // wie Python v[:n] (Codepunkte, nicht UTF-16)
  function wgChartClean(c) {
    var ser = ['bar', 'hbar', 'line', 'area'], pid = function (v) { return typeof v === 'string' && WG_CHART_PID.test(v) ? v : ''; };
    Object.keys(c).forEach(function (k) { if (WG_CHART_KEYS.indexOf(k) < 0) delete c[k]; });
    if (['bar', 'hbar', 'line', 'area', 'pie', 'donut', 'number'].indexOf(c.type) < 0) c.type = 'bar';
    c.x = pid(c.x);                                                              // _spec_pid
    if (['count', 'sum', 'avg', 'min', 'max', 'pct_checked'].indexOf(c.agg) < 0) c.agg = 'count';
    c.y = c.agg === 'count' ? '' : pid(c.y);
    if (['x', 'y_desc', 'y_asc', 'manual'].indexOf(c.sort) < 0) c.sort = 'x';
    if (['num', 'pct', 'eur'].indexOf(c.fmt) < 0) c.fmt = 'num';
    if (c.agg === 'pct_checked') c.fmt = 'pct';
    if (['day', 'week', 'month', 'quarter', 'year'].indexOf(c.bucket) < 0) delete c.bucket;
    if (c.status !== true) delete c.status;
    if (!(ser.indexOf(c.type) >= 0 && pid(c.series) && c.series !== 'title')) delete c.series;
    // int in Python: ganzzahlig und ohne Exponent im JSON (< 1e21)
    if (typeof c.limit === 'number' && Math.round(c.limit) === c.limit && Math.abs(c.limit) < 1e21) c.limit = Math.max(3, Math.min(50, c.limit)); else delete c.limit;
    if (!((c.type === 'line' || c.type === 'area') && c.cumulative === true)) delete c.cumulative;
    if (!(['bar', 'hbar', 'area'].indexOf(c.type) >= 0 && c.stack === true && c.series)) delete c.stack;
    if (c.empty !== 'show') delete c.empty;
    if (!(typeof c.goal === 'number' && isFinite(c.goal) && Math.abs(c.goal) < 1e12)) delete c.goal;
    if (c.sort === 'manual' && Array.isArray(c.order)) {
      var ord = c.order.slice(0, 50).filter(function (x) { return typeof x === 'string' && x && x.indexOf('<') < 0; }).map(function (x) { return wgCp(x, 64); });
      if (ord.length) c.order = ord; else delete c.order;
    } else delete c.order;
    c.view = typeof c.view === 'string' && !/[\x00-\x1f<>"'&]/.test(c.view) ? wgCp(c.view, 64) : '';   // page_widgets._id
    if (!(typeof c.db === 'number' && c.db > 0 && Math.round(c.db) === c.db && c.db < 9223372036854775808)) c.db = null;
    return c;
  }
  function wgFmt(v, fmt) {
    if (v == null || typeof v !== 'number' || !isFinite(v)) return '–';
    return fmt === 'pct' ? pctText(v) : fmt === 'eur' ? fEur.format(v) : fNum.format(v);
  }
  // Countdown: Tage nach Kalendertagen (wie der Server beim Veroeffentlichen); "auto" unter einem Tag Std./Min.
  function wgCountdown(cfg, now) {
    if (!cfg.date || !/^\d{4}-\d{2}-\d{2}$/.test(cfg.date)) return null;
    var q = cfg.date.split('-'), hm = /^\d{2}:\d{2}$/.test(cfg.time || '') ? cfg.time.split(':') : null;
    var tgt = new Date(+q[0], +q[1] - 1, +q[2], hm ? +hm[0] : 0, hm ? +hm[1] : 0);
    var since = cfg.dir === 'since', ms = since ? now - tgt : tgt - now;
    var day0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()), dayT = new Date(+q[0], +q[1] - 1, +q[2]);
    var days = Math.round((since ? day0 - dayT : dayT - day0) / 86400000);
    if (cfg.unit === 'auto' && hm && ms > 0 && ms < 86400000) {
      var h = Math.floor(ms / 3600000), m = Math.floor(ms % 3600000 / 60000);
      return since ? T('seit {h} Std. {m} Min.', { h: h, m: m }) : T('noch {h} Std. {m} Min.', { h: h, m: m });
    }
    if (days <= 0) return T('heute');
    return since ? T('seit {n} {n:Tag|Tagen}', { n: days }) : T('noch {n} {n:Tag|Tage}', { n: days });
  }
  function WidgetTool(o) {
    var d = o.data || {};
    this.data = JSON.parse(JSON.stringify(d));           // Regel 0: unbekannte Felder bleiben erhalten
    if (!this.data.kind) this.data.kind = 'metric';
    if (WG_KINDS.indexOf(this.data.kind) >= 0) {
      this.data.v = 1;
      // eben eingefuegt: Einstellungen gleich oeffnen. Merker an diesem Block (ID, sonst diese Instanz), nicht seitenweit -
      // sonst nahm ein anderes Widget, das in den 3 s neu gezeichnet wurde (live: Server lehnt ab -> Seite neu gebunden),
      // das Panel (Bugs-DB 2361). Editor.js (Werkzeugkasten): erst ein Vorlage-Block nur lesend ohne cfg (composeBlockData),
      // dann der echte Block mit dessen Daten (cfg schon gesetzt) - die Vorlage merkt vor, der naechste echte Block uebernimmt
      var now = Date.now(), mine = { at: now, id: (o.block && o.block.id) || null, inst: this };
      if (!d.cfg && !S.loading) S.wgNew = o.readOnly ? { at: now, pend: true } : mine;
      else if (!o.readOnly && !S.loading && S.wgNew && S.wgNew.pend && now - S.wgNew.at < 1000) S.wgNew = mine;
      this.data.cfg = Object.assign(wgDefaults(this.data.kind), this.data.cfg || {});
    }
    this.block = o.block; this.ro = !!o.readOnly; this.pv = null; this.schemas = {};
  }
  WidgetTool.isReadOnlySupported = true;
  // Unterseiten heissen im Menue wie in Notion schlicht "Unterseiten" (kein Widget im engeren Sinn); kw: weitere Suchbegriffe
  // fuer das "/"-Menue beider Editoren (Tiptap: pm-editor.js toolSlash, Editor.js: slashKw unten)
  var WG_KW = { subpages: 'unterseiten galerie gallery subpages kinderseiten child pages liste' };
  WidgetTool.toolbox = WG_KINDS.map(function (k) {
    return { title: k === 'subpages' ? T('Unterseiten') : T('Widget: {art}', { art: WG_NAMES[k] }), icon: wgIcon(k), data: { kind: k }, kw: WG_KW[k] || '' };
  });
  WidgetTool.prototype.render = function () {
    var self = this, w = el('div', 'wg-blk'); this.w = w; isolate(w);
    this.card = el('div'); w.appendChild(this.card);
    this.card.addEventListener('click', function (e) { if (e.target.closest('a')) return; if (self.editable() && !self.panel) self.openPanel(); });
    WG.add(this); this.draw();
    (function wait(n) {                                   // 4288: ob es in einer Kopie steht, zeigt sich erst eingehaengt
      setTimeout(function () { if (w.isConnected) { if (!self.panel) self.draw(); } else if (n > 0) wait(n - 1); }, 80);
    })(25);
    if (wgServer(this.data) && !S.loading && S.cur && !(this.block && S.wvals && this.block.id in S.wvals)) wgSoon();   // z. B. im eben aufgeklappten Toggle
    if (wgMine(this) && this.editable()) (function wait(n) {
      setTimeout(function () {
        if (self.panel || !wgMine(self) || Date.now() - S.wgNew.at > 3000) return;
        if (w.isConnected) { S.wgNew = null; self.openPanel(); } else if (n > 0) wait(n - 1);
      }, 80);
    })(25);
    return w;
  };
  // Gehoert der Merker "eben eingefuegt" zu diesem Block? (gleiche Block-ID - Editor.js baut neu - oder dieselbe Instanz)
  function wgMine(x) {
    var m = S.wgNew, bid = x.block && x.block.id;
    return !!m && (m.inst === x || (!!m.id && bid === m.id));
  }
  WidgetTool.prototype.editable = function () { return !this.ro && !readOnly() && WG_KINDS.indexOf(this.data.kind) >= 0; };
  WidgetTool.prototype.destroy = function () { clearInterval(this.tick); WG.delete(this); if (this.panel && this.panel.classList.contains('wg-panel-float')) { clearInterval(this.floatT); document.body.classList.remove('wg-sheet'); if (this.floatRs) removeEventListener('resize', this.floatRs); this.floatRs = this.placeFloat = null; this.panel.remove(); this.panel = null; } };
  WidgetTool.prototype.changed = function () {
    if (S.loading) return;
    if (this.data.kind === 'chart' && this.data.cfg && typeof this.data.cfg === 'object') wgChartClean(this.data.cfg);
    if (this.block && this.block.dispatchChange) this.block.dispatchChange(); else { S.dirtyBody = true; schedule(); }
  };
  // 4288: Werte gibt es nur fuer die Widgets, die die Seite selbst speichert. Der Inhalt einer Kopie gehoert nicht dazu -
  // ein Widget darin kann dieselbe Block-ID wie eines der Seite haben
  function wgInCopy(x) { return !!(x.w && x.w.closest('.hk-sync.copy')); }
  WidgetTool.prototype.value = function () {
    if (this.pv) return this.pv;
    if (!this.w || !this.w.isConnected || wgInCopy(this)) return null;   // noch nicht eingehaengt: ob Kopie, steht nicht fest
    var bid = this.block && this.block.id;
    return (S.wvals && bid && S.wvals[bid]) || null;
  };
  // Widget-Design-Runde (9.11.): gemeinsames Geruest je Art - Kopf (Symbol + Titel einzeilig), grosser Wert in Textfarbe mit
  // kleiner Einheit, gedaempfte Kontextzeile, strukturierter Inhalt; "nicht eingerichtet" als ruhiger Leerzustand (.wg-empty)
  var WG_HINT = { countdown: T('Datum wählen'), progress: T('Quelle und Ziel wählen'), metric: T('Datenbank und Rechenart wählen'),
    quote: T('Zitate eintragen oder Datenbank wählen'), weather: T('Ort suchen'), habit: T('Datenbank und Häkchen wählen'),
    chart: T('Datenbank und Gruppierung wählen'), upcoming: T('Quellen wählen'), reading: T('BookOrbit verbinden'), clock: '' };
  var WG_AGG = { count: T('Anzahl'), sum: T('Summe'), avg: T('Durchschnitt'), min: T('Min'), max: T('Max'), pct_checked: T('% angehakt'),
    open: T('Offene Aufgaben'), due_today: T('Heute fällig'), overdue: T('Überfällig'), done_week: T('Diese Woche erledigt') };
  var WG_FLAME = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2c1 3.5 5 6 5 11a5 5 0 0 1-10 0c0-2.2 1-3.8 2.3-5 .2 1.6 1 2.7 2.2 3.2C11 8.6 11.3 5.3 12 2z"/></svg>';
  // Zahl als Text -> grosser Wert mit kleiner Einheit ("2.250,00 €" -> 2.250,00 + <small>€</small>, "62 %" -> 62 + <small>%</small>)
  function wgVal(txt, cls) {
    var v = el('div', 'wg-v' + (cls ? ' ' + cls : '')), s = String(txt == null ? '–' : txt);
    var m = /^(.*?[\d)])\s*([^\d\s.,\-−+()]{1,4})$/.exec(s), m2 = !m && /^([^\d\-−+\s]{1,4})\s*(.*\d.*)$/.exec(s);
    if (m) { v.appendChild(document.createTextNode(m[1])); v.appendChild(el('small', null, m[2])); }
    else if (m2) { v.appendChild(el('small', null, m2[1])); v.appendChild(document.createTextNode(m2[2])); }
    else v.textContent = s;
    v.title = s;
    return v;
  }
  function wgBar(pct, label) {
    var bar = el('div', 'wg-bar'), fill = el('span', 'wg-fill'), p = Math.max(0, Math.min(100, pct || 0));
    fill.style.width = p.toFixed(1) + '%'; bar.appendChild(fill);
    bar.setAttribute('role', 'progressbar'); bar.setAttribute('aria-valuemin', '0'); bar.setAttribute('aria-valuemax', '100'); bar.setAttribute('aria-valuenow', String(Math.round(p)));
    if (label) bar.setAttribute('aria-label', label);
    return bar;
  }
  // Countdown in Teilen: Zahl gross, Einheit klein, Zieldatum als Kontext
  function wgCdParts(cfg, now) {
    if (!cfg.date || !/^\d{4}-\d{2}-\d{2}$/.test(cfg.date)) return null;
    var q = cfg.date.split('-'), hm = /^\d{2}:\d{2}$/.test(cfg.time || '') ? cfg.time.split(':') : null;
    var tgt = new Date(+q[0], +q[1] - 1, +q[2], hm ? +hm[0] : 0, hm ? +hm[1] : 0), since = cfg.dir === 'since', ms = since ? now - tgt : tgt - now;
    var day0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()), dayT = new Date(+q[0], +q[1] - 1, +q[2]);
    var days = Math.round((since ? day0 - dayT : dayT - day0) / 86400000);
    // Countdown wie iOS (9.11.): vorbei -> "Ziel erreicht", "seit" in der Zukunft -> "Noch nicht erreicht"; mit Uhrzeit (auto) zaehlt die Uhrzeit
    if (cfg.unit === 'auto' && hm && ms <= 0) return { since: since, done: true, day: dayT };
    if (cfg.unit === 'auto' && hm && ms < 86400000) return { since: since, h: Math.floor(ms / 3600000), m: Math.floor(ms % 3600000 / 60000), day: dayT };
    if (days < 0) return { since: since, done: true, day: dayT };
    return { since: since, n: days, day: dayT };
  }
  WidgetTool.prototype.empty = function (body, kind) {
    var c = this.card, e = el('div', 'wg-empty'), ic = el('span', 'wg-empty-ic'); ic.innerHTML = wgIcon(kind); e.appendChild(ic);
    c.classList.add('wg-unset');
    if (this.editable()) {
      e.appendChild(el('div', 'wg-empty-a', T('{art} einrichten', { art: WG_NAMES[kind] || T('Widget') })));
      if (WG_HINT[kind]) e.appendChild(el('div', 'wg-empty-h', WG_HINT[kind]));
    } else e.appendChild(el('div', 'wg-empty-a', T('Noch nicht eingerichtet')));
    body.appendChild(e);
  };
  WidgetTool.prototype.draw = function () {
    var self = this, d = this.data, c = this.card, cfg = d.cfg || {};
    clearInterval(this.tick); this.tick = null;
    c.className = 'wg wg-' + (d.size === 's' || d.size === 'l' ? d.size : 'm') + ' wg-' + ((d.style || (d.kind === 'subpages' ? 'plain' : 'card')) === 'plain' ? 'plain' : 'card')
      + (COLORS.indexOf(d.accent) >= 0 ? ' wg-a-' + d.accent : '') + (this.editable() ? ' wg-ed' : '');
    c.textContent = '';
    c.dataset.kind = String(d.kind || '');
    if (WG_KINDS.indexOf(d.kind) < 0) { c.appendChild(el('div', 'wg-note', T('Widget – neuere Version nötig'))); return; }
    if (d.title) {
      var hd = el('div', 'wg-h'), hi = el('span', 'wg-hi'); hi.innerHTML = wgIcon(d.kind); hi.setAttribute('aria-hidden', 'true');
      var tt = el('div', 'wg-t', String(d.title)); tt.title = String(d.title);
      hd.appendChild(hi); hd.appendChild(tt); c.appendChild(hd);
    }
    var body = el('div', 'wg-b'); c.appendChild(body);
    if (d.kind === 'clock') {
      var fmt = { hour: '2-digit', minute: '2-digit', hour12: cfg.h24 === false };
      if (cfg.sec) fmt.second = '2-digit';
      var fd = { weekday: 'long', day: 'numeric', month: 'long' }, fdS = { weekday: 'short', day: 'numeric', month: 'short' }, fhm = { hour: '2-digit', minute: '2-digit', hour12: cfg.h24 === false };
      if (cfg.tz) { fmt.timeZone = fd.timeZone = fdS.timeZone = fhm.timeZone = cfg.tz; }
      var ft, fdt, fds, fh;
      try { ft = new Intl.DateTimeFormat(window.SAGA_LOCALE, fmt); fdt = new Intl.DateTimeFormat(window.SAGA_LOCALE, fd); fds = new Intl.DateTimeFormat(window.SAGA_LOCALE, fdS); fh = new Intl.DateTimeFormat(window.SAGA_LOCALE, fhm); }
      catch (e) { ft = fh = new Intl.DateTimeFormat(window.SAGA_LOCALE, { hour: '2-digit', minute: '2-digit' }); fdt = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'long', day: 'numeric', month: 'long' }); fds = fdt; }
      var city = cfg.tz ? String(cfg.tz).split('/').pop().replace(/_/g, ' ') : '';
      var v = el('div', 'wg-v wg-clock'), sub = el('div', 'wg-sub'), hands = null;
      if (cfg.analog) {
        var NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), wrap = el('div', 'wg-clock-a');
        svg.setAttribute('viewBox', '0 0 100 100'); svg.setAttribute('class', 'wg-analog'); svg.setAttribute('aria-hidden', 'true');
        var mk = function (tag, a) { var x = document.createElementNS(NS, tag); Object.keys(a).forEach(function (k) { x.setAttribute(k, a[k]); }); svg.appendChild(x); return x; };
        mk('circle', { cx: 50, cy: 50, r: 46, 'class': 'wg-face' });
        for (var i = 0; i < 12; i++) { var q4 = i % 3 === 0; mk('line', { x1: 50, y1: 7.5, x2: 50, y2: q4 ? 15 : 12, 'class': 'wg-tick' + (q4 ? ' wg-tick-q' : ''), transform: 'rotate(' + i * 30 + ' 50 50)' }); }
        hands = ['h', 'm', 's'].filter(function (k) { return k !== 's' || cfg.sec; }).map(function (k) {
          return [k, mk('line', { x1: 50, y1: k === 's' ? 60 : 54, x2: 50, y2: k === 'h' ? 27 : k === 'm' ? 15 : 12, 'class': 'wg-hand wg-hand-' + k })];
        });
        mk('circle', { cx: 50, cy: 50, r: 3, 'class': 'wg-pin' }); if (cfg.sec) mk('circle', { cx: 50, cy: 50, r: 1.6, 'class': 'wg-pin-s' });
        wrap.appendChild(svg); wrap.appendChild(sub); body.appendChild(wrap);
      } else { body.appendChild(v); body.appendChild(sub); }
      var paint = function () {
        var now = new Date();
        if (hands) {
          sub.textContent = fh.format(now) + ' · ' + fds.format(now) + (city ? ' · ' + city : '');
          var parts = {}; (ft.formatToParts ? new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: 'numeric', second: 'numeric', hour12: false, timeZone: cfg.tz || undefined }).formatToParts(now) : [])
            .forEach(function (p) { parts[p.type] = +p.value; });
          var H = (parts.hour || 0) % 12, M = parts.minute || 0, Sx = parts.second || 0;
          hands.forEach(function (x) { var a = x[0] === 'h' ? (H + M / 60) * 30 : x[0] === 'm' ? (M + Sx / 60) * 6 : Sx * 6; x[1].setAttribute('transform', 'rotate(' + a.toFixed(1) + ' 50 50)'); });
        } else { v.textContent = ft.format(now); sub.textContent = fdt.format(now) + (city ? ' · ' + city : ''); }
      };
      paint(); this.tick = setInterval(function () { if (!self.w.isConnected) { self.destroy(); return; } if (!document.hidden) paint(); }, cfg.sec ? 1000 : 15000);
      return;
    }
    if (d.kind === 'countdown') {
      if (!cfg.date) { this.empty(body, 'countdown'); return; }
      var cv = el('div', 'wg-v'), when = el('div', 'wg-sub'); body.appendChild(cv); body.appendChild(when);
      var paintC = function () {
        var p = wgCdParts(cfg, new Date()); cv.textContent = ''; cv.classList.remove('wg-v-st', 'wg-v-mu');
        if (!p) cv.textContent = '–';
        else if (p.h != null) { cv.appendChild(document.createTextNode(String(p.h))); cv.appendChild(el('small', null, T('Std.'))); cv.appendChild(document.createTextNode(' ' + p.m)); cv.appendChild(el('small', null, T('Min.'))); }
        else if (p.done) { cv.textContent = p.since ? T('Noch nicht erreicht') : T('Ziel erreicht##Countdown'); cv.classList.add('wg-v-st'); cv.classList.toggle('wg-v-mu', p.since); }
        else if (!p.n) cv.textContent = T('Heute');
        else { cv.appendChild(document.createTextNode(fNum.format(p.n))); cv.appendChild(el('small', null, T('{n} {n:Tag|Tage}', { n: p.n }).replace(String(p.n), '').trim())); }
        cv.title = wgCountdown(cfg, new Date()) || '';
        var ds = p ? fCalcDay2.format(p.day) + (cfg.time ? ' · ' + cfg.time : '') : '';
        when.textContent = p ? (p.since ? T('seit {datum}', { datum: ds }) : T('bis {datum}', { datum: ds })) : '';
      };
      paintC(); this.tick = setInterval(function () { if (!self.w.isConnected) { self.destroy(); return; } if (!document.hidden) paintC(); }, 60000);
      return;
    }
    var w = d.kind === 'progress' && cfg.src !== 'db' && cfg.src !== 'tasks' ? { value: +cfg.value || 0, max: +cfg.max || 100 } : this.value();
    if (wgServer(d) && remoteId(S.cur && S.cur.id) && S.wUnsupported) { body.appendChild(el('div', 'wg-note', T('Widget nur auf dem Ursprungsserver'))); return; }
    if (wgServer(d) && S.wMissing) { body.appendChild(el('div', 'wg-note', T('Werte gibt es erst mit einer neueren Server-Version'))); return; }
    if (WG_KINDS2.indexOf(d.kind) >= 0 && remoteId(S.cur && S.cur.id) && (S.wUnsupported2 || (S.wUnsupportedKinds || []).indexOf(d.kind) >= 0)) { body.appendChild(el('div', 'wg-note', T('Widget nur auf dem Ursprungsserver'))); return; }
    if (w && w.error === 'bad_cfg') { this.empty(body, d.kind); return; }
    if (w && w.error) {
      body.appendChild(el('div', 'wg-note wg-err', WG_ERR[w.error] || WG_ERR.bad_cfg));
      if (this.editable() && (w.error === 'gone' || w.error === 'no_access')) {   // Regel 9: naechster Schritt - echter Knopf, oeffnet Einrichten
        var rb = el('button', 'wg-relink', T('Quelle neu wählen')); rb.type = 'button';
        rb.addEventListener('click', function (e) { e.stopPropagation(); e.preventDefault(); if (!self.panel) self.openPanel(); });
        body.appendChild(rb);
      }
      return;
    }
    if (WG_KINDS2.indexOf(d.kind) >= 0) { this.draw2(body, w); return; }
    var srcName = function () {                              // Kontextzeile: Rechenart und Quelle (Name nur, wenn ich die Datenbank sehe)
      if (cfg.src === 'tasks') return d.kind === 'metric' ? WG_AGG[cfg.agg] || WG_AGG.open : T('Saga-Aufgaben');
      var db = cfg.db && (S.pages || []).concat(S.shared || []).filter(function (x) { return x.id === cfg.db; })[0];
      return [d.kind === 'metric' ? WG_AGG[cfg.agg] : '', db ? label(db) : (w.src_name || '')].filter(Boolean).join(' · ');   // src_name: Server (z. B. foederierte Kopie)
    };
    if (d.kind === 'progress') {
      // Fix27 #10: Zahl wie gerechnet (auch ueber 100 %), Balken hoechstens voll; darueber Marker "+n %" (Regel 7)
      var pv = w ? w.value : null, mx = w ? w.max : null, raw = typeof pv === 'number' && typeof mx === 'number' && mx > 0 ? Math.max(0, pv / mx * 100) : 0;
      body.appendChild(w ? wgVal(pctText(raw)) : el('div', 'wg-v', '…'));
      var pb = wgBar(raw, d.title || WG_NAMES.progress); if (raw > 100) c.classList.add('wg-over'); body.appendChild(pb);
      if (w) {
        var r2 = el('div', 'wg-row2'); r2.appendChild(el('span', 'wg-sub', T('{a} von {b}', { a: wgFmt(pv, w.fmt), b: wgFmt(mx, w.fmt) })));
        if (raw > 100.05) r2.appendChild(el('span', 'wg-chip wg-chip-over', '+' + pctText(raw - 100)));   // N5: neutral (Akzent), nicht gruen
        else if (raw >= 99.95) r2.appendChild(el('span', 'wg-chip', '✓ ' + T('Ziel erreicht')));
        body.appendChild(r2);
        var sn = cfg.src === 'db' || cfg.src === 'tasks' ? srcName() : ''; if (sn) body.appendChild(el('div', 'wg-f', sn));
      }
      return;
    }
    if (d.kind === 'metric') {
      body.appendChild(w ? wgVal(wgFmt(w.value, w.fmt)) : el('div', 'wg-v', '…'));
      // Kontextzeile direkt unter dem Wert (wie Uhr/Countdown); weg, wenn sie nur den Titel wiederholt (N6)
      var ms = w ? srcName() : '', same = function (a, b) { return String(a || '').trim().toLocaleLowerCase() === String(b || '').trim().toLocaleLowerCase(); };
      if (ms && !same(ms, d.title)) body.appendChild(el('div', 'wg-sub wg-ctx', ms));
      if (w && typeof w.max === 'number') {
        var pm = w.max ? Math.max(0, (w.value || 0) / w.max * 100) : 0;
        if (pm > 100) c.classList.add('wg-over');
        body.appendChild(wgBar(pm, T('Ziel: {wert}', { wert: wgFmt(w.max, w.fmt) })));
        var r3 = el('div', 'wg-row2'); r3.appendChild(el('span', 'wg-sub', T('{pct} vom Ziel {wert}', { pct: pctText(pm), wert: wgFmt(w.max, w.fmt) })));
        if (pm > 100.05) r3.appendChild(el('span', 'wg-chip wg-chip-over', '+' + pctText(pm - 100)));
        body.appendChild(r3);
      }
      return;
    }
    // Zitat: Auswahl immer durch den Server (Tag des Betrachters + Block-ID bzw. zufaellig), auch bei eigenen Texten.
    // Endet der Text mit "- Name" bzw. "— Name", steht die Quelle in einer eigenen Zeile.
    var txt = w ? w.text : null;
    if (w && !txt) { this.empty(body, 'quote'); return; }
    if (!w) { body.appendChild(el('div', 'wg-note', '…')); return; }
    var src = null, mq = /^([\s\S]{8,}?(?:[.!?…"“”»«’']|\n))\s*(?:—|–|--)\s*(\p{Lu}[^—–\n]{1,59})$/u.exec(String(txt).trim());
    if (mq && mq[2].trim().split(/\s+/).length <= 6 && !/[.!?…:]$/.test(mq[2].trim())) { txt = mq[1]; src = mq[2].trim(); }
    var qw = el('figure', 'wg-qw'); qw.style.margin = '0';
    var qm = el('span', 'wg-qm', '“'); qm.setAttribute('aria-hidden', 'true'); qw.appendChild(qm);
    var bq = el('blockquote', 'wg-q', txt); bq.title = String(w.text); qw.appendChild(bq);
    if (src) qw.appendChild(el('figcaption', 'wg-qs', '— ' + src));
    body.appendChild(qw);
  };
  var fCalcDay2 = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
  // 2.5 Paket 4: Anzeige der Etappe-2-Arten (Werte immer vom Server: W.data)
  var WMO = [[0, '☀️', T('Klar')], [1, '🌤️', T('Überwiegend klar')], [2, '⛅', T('Teils bewölkt')], [3, '☁️', T('Bedeckt')], [45, '🌫️', T('Nebel')],
    [51, '🌦️', T('Nieselregen')], [61, '🌧️', T('Regen')], [66, '🌧️', T('Gefrierender Regen')], [71, '🌨️', T('Schnee')], [77, '🌨️', T('Schneegriesel')],
    [80, '🌦️', T('Regenschauer')], [85, '🌨️', T('Schneeschauer')], [95, '⛈️', T('Gewitter')]];
  function wmo(code) { var r = ['·', '']; WMO.forEach(function (x) { if (typeof code === 'number' && code >= x[0]) r = [x[1], x[2]]; }); return r; }
  // Eigene Linien-Symbole statt Emoji (wie die SF-Symbole der Apps): Emoji sehen je System anders aus, Apples Nebel-Emoji
  // ist z. B. ein graues Quadrat. Sonne/Blitz in der Akzentfarbe, Wolken/Regen/Schnee in der Schriftfarbe.
  var WX_SVG = {
    sun: '<circle cx="12" cy="12" r="4.2" class="wx-acc"/><path class="wx-acc" d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/>',
    part: '<circle cx="8.5" cy="8.5" r="3.2" class="wx-acc"/><path class="wx-acc" d="M8.5 2.2v1.6M2.2 8.5h1.6M4 4l1.1 1.1M13 4l-1.1 1.1"/><path d="M8 19.5h9a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6 1.3A2.9 2.9 0 0 0 8 19.5z"/>',
    cloud: '<path d="M7 18.5h10.5a4 4 0 0 0 .5-8 5.8 5.8 0 0 0-11.1 1.5A3.3 3.3 0 0 0 7 18.5z"/>',
    fog: '<path d="M7 13.5h10.5a3.6 3.6 0 0 0 .5-7.1 5.3 5.3 0 0 0-10.1 1.3A3 3 0 0 0 7 13.5z"/><path d="M4 17h16M6 20.5h12"/>',
    drizzle: '<path d="M7 14.5h10.5a3.8 3.8 0 0 0 .5-7.5 5.5 5.5 0 0 0-10.5 1.4A3.1 3.1 0 0 0 7 14.5z"/><path class="wx-wet" d="M9 17.5v1M13 17.5v1M17 17.5v1"/>',
    rain: '<path d="M7 13.5h10.5a3.8 3.8 0 0 0 .5-7.5 5.5 5.5 0 0 0-10.5 1.4A3.1 3.1 0 0 0 7 13.5z"/><path class="wx-wet" d="M8.5 16.5l-1 3M12.5 16.5l-1 3M16.5 16.5l-1 3"/>',
    snow: '<path d="M7 13.5h10.5a3.8 3.8 0 0 0 .5-7.5 5.5 5.5 0 0 0-10.5 1.4A3.1 3.1 0 0 0 7 13.5z"/><path d="M8.5 17.2v2.6M7.2 18.5h2.6M15.5 17.2v2.6M14.2 18.5h2.6"/>',
    storm: '<path d="M7 13.5h10.5a3.8 3.8 0 0 0 .5-7.5 5.5 5.5 0 0 0-10.5 1.4A3.1 3.1 0 0 0 7 13.5z"/><path class="wx-acc" d="M12.5 14.5l-2 3.5h3l-2 3.5"/>'
  };
  function wxKind(code) {
    if (typeof code !== 'number') return null;
    if (code >= 95) return 'storm'; if (code >= 85) return 'snow'; if (code >= 80) return 'rain'; if (code >= 71) return 'snow';
    if (code >= 61) return 'rain'; if (code >= 51) return 'drizzle'; if (code >= 45) return 'fog'; if (code >= 3) return 'cloud';
    if (code >= 1) return 'part'; return 'sun';
  }
  function wxIcon(code, cls) {
    var k = wxKind(code), w = wmo(code), s = el('span', cls + ' wx-svg');
    s.setAttribute('role', 'img'); s.setAttribute('aria-label', w[1]);
    if (!k) { s.textContent = '·'; return s; }
    s.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + WX_SVG[k] + '</svg>';
    return s;
  }
  var fWd = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'short' }), fDm = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: 'numeric', month: 'short' });
  function dayOf(s) { var q = String(s).slice(0, 10).split('-'); return new Date(+q[0], +q[1] - 1, +q[2]); }
  WidgetTool.prototype.draw2 = function (body, w) {
    var self = this, d = this.data, data = w && w.data;
    if (!w) { body.appendChild(el('div', 'wg-note', '…')); return; }
    if (!data) { body.appendChild(el('div', 'wg-note', T('Noch keine Werte'))); return; }
    if (d.kind === 'weather') {
      var u = data.units === 'imperial' ? '°F' : '°C', now = data.now || {}, top = el('div', 'wx-now'), ic = wmo(now.code);
      top.appendChild(wxIcon(now.code, 'wx-ic'));
      top.appendChild(wgVal((typeof now.t === 'number' ? fNum.format(Math.round(now.t)) : '–') + '\u00a0' + u));
      var meta = el('span', 'wg-sub', (data.place ? data.place + ' · ' : '') + ic[1] + (typeof now.wind === 'number' ? ' · ' + T('Wind {v} {u}', { v: fNum.format(Math.round(now.wind)), u: data.units === 'imperial' ? 'mph' : 'km/h' }).replace(/(\d) (mph|km\/h)/, '$1\u00a0$2') : ''));
      top.appendChild(meta); body.appendChild(top);
      var days = (data.days || []).slice(1);
      if (days.length) {
        var row = el('div', 'wx-days'); row.style.setProperty('--wxn', String(days.length));
        days.forEach(function (x) {
          var c = el('div', 'wx-day'), dd = dayOf(x.d);
          c.appendChild(el('span', 'wx-wd', fWd.format(dd)));
          c.appendChild(wxIcon(x.code, 'wx-ic2'));
          var mm = el('span', 'wx-mm', (typeof x.max === 'number' ? Math.round(x.max) : '–') + '° ');
          mm.appendChild(el('span', 'wx-lo', (typeof x.min === 'number' ? Math.round(x.min) : '–') + '°'));
          c.appendChild(mm);
          c.appendChild(el('span', 'wx-rain', typeof x.rain === 'number' && x.rain > 0 ? '💧' + x.rain + '\u00a0%' : ''));
          row.appendChild(c);
        });
        body.appendChild(row);
      }
      body.appendChild(el('div', 'wx-src', T('Wetterdaten: Open-Meteo.com') + (data.stale ? ' · ' + T('Stand von vorhin') : '')));
      return;
    }
    if (d.kind === 'habit') {
      var nd = (data.days || []).length || 7, tb = el('div', 'hb-grid' + (nd > 7 ? ' hb-heat' : '')), hd = el('div', 'hb-row hb-head'), hc = el('div', 'hb-cells');
      tb.style.setProperty('--hbn', String(nd));
      hd.appendChild(el('span', 'hb-name', '')); hd.appendChild(hc); hd.appendChild(el('span', 'hb-st', ''));
      (data.days || []).forEach(function (x) { var dd = dayOf(x); hc.appendChild(el('span', 'hb-d', nd > 7 ? (dd.getDate() % 5 === 0 || x === data.today ? String(dd.getDate()) : '') : fWd.format(dd).slice(0, 2))); });
      hd.setAttribute('aria-hidden', 'true'); tb.appendChild(hd);
      (data.habits || []).forEach(function (h) {
        var r = el('div', 'hb-row'), nm = el('span', 'hb-name', h.name || ''), cells = el('div', 'hb-cells'); nm.title = h.name || '';
        r.appendChild(nm); r.appendChild(cells);
        (h.done || []).forEach(function (on, i) {
          var day = data.days[i], b = el(data.can_check ? 'button' : 'span', 'hb-c' + (on ? ' hb-on' : '') + (day === data.today ? ' hb-today' : ''));
          b.setAttribute('aria-label', (h.name || '') + ', ' + fDm.format(dayOf(day)) + ': ' + (on ? T('erledigt') : T('offen')));
          if (data.can_check) {
            b.type = 'button'; b.setAttribute('aria-pressed', on ? 'true' : 'false');
            b.addEventListener('click', function (e) { e.stopPropagation(); self.habit(h.pid, day, !on, b); });
          } else b.setAttribute('role', 'img');
          cells.appendChild(b);
        });
        var st = el('span', 'hb-st'), sk = el('small'), fl = el('span', 'hb-fl'); fl.innerHTML = WG_FLAME;
        st.appendChild(el('b', null, pctText(h.pct)));
        sk.appendChild(fl); sk.appendChild(document.createTextNode(String(h.streak || 0))); st.appendChild(sk);
        st.title = T('Erfolgsquote {pct} %, {n} {n:Tag|Tage} in Folge', { pct: h.pct, n: h.streak }) + (data.goal ? ' · ' + T('Ziel: {n} pro Woche, diese Woche {k}', { n: data.goal, k: h.week }) : '');
        r.appendChild(st); tb.appendChild(r);
      });
      body.appendChild(tb);
      // N7: schmale Karte zeigt weniger Tage als die Quote abdeckt -> Hinweis (CSS blendet je Breite den passenden ein)
      if (nd > 7) {
        var cut = el('div', 'wg-f hb-cut' + (nd > 14 ? ' hb-cut-30' : ''));
        if (nd > 14) cut.appendChild(el('span', 'hb-cut14', T('letzte {n} Tage', { n: 14 })));
        cut.appendChild(el('span', 'hb-cut7', T('letzte {n} Tage', { n: 7 })));
        body.appendChild(cut);
      }
      if (!data.can_check) body.appendChild(el('div', 'wg-f', T('Nur lesen – zum Abhaken braucht es „Bearbeiten“ an der Datenbank.')));
      return;
    }
    if (d.kind === 'subpages') { this.drawSp(body, data); return; }
    if (d.kind === 'reading') {                         // 2.5: BookOrbit der betrachtenden Person (static/bookorbit.js)
      var BO = HK.bookorbit;
      if (!BO) { body.appendChild(el('div', 'wg-note', '…')); return; }
      if (data.state !== 'ok') { body.appendChild(BO.hint(data.state)); return; }
      if (data.show === 'goal') BO.goal(data.goal, body);
      else if (data.show === 'streak') BO.streak(data.streak, body);
      else {
        var bl = el('div', 'bo-list');
        (data.books || []).forEach(function (b) { bl.appendChild(BO.book(b, { compact: d.size === 's', menu: true })); });
        if (!(data.books || []).length) bl.appendChild(el('div', 'wg-note', T('Gerade kein Buch')));
        body.appendChild(bl);
        if (data.more) body.appendChild(el('div', 'wg-sub', T('und {n} weitere', { n: data.more })));
      }
      if (data.stale) body.appendChild(el('div', 'wg-f', T('Stand von vorhin')));
      return;
    }
    if (d.kind === 'upcoming') {
      // Agenda: Tagekoepfe, einheitliche Symbolspalte (Aufgabe = Kreis, Termin = Punkt), Zeit rechts; Groesse S = 4 Eintraege
      // ohne Tagekoepfe (Tag steht dann rechts), L = Titel zweizeilig mit Kalender
      var items = data.items || [], small = d.size === 's', more = data.more || 0;
      if (small && items.length > 4) { more += items.length - 4; items = items.slice(0, 4); }
      if (!items.length) body.appendChild(el('div', 'wg-note', T('Nichts in den nächsten {n} {n:Tag|Tagen}', { n: data.days || 7 })));
      var last = null, list = el('div', 'up-list'), t0 = dayOf(data.from || ymd(new Date()));
      var dayName = function (dd) { var diff = Math.round((dd - t0) / 86400000); return diff === 0 ? T('Heute') : diff === 1 ? T('Morgen') : fWd.format(dd) + ', ' + fDm.format(dd); };
      items.forEach(function (x) {
        var dd = dayOf(x.start), key = x.overdue ? 'over' : ymd(dd);
        if (key !== last && !small) { last = key; list.appendChild(el('div', 'up-day' + (x.overdue ? ' up-day-over' : ''), x.overdue ? T('Überfällig') : dayName(dd))); }
        var it = el(x.note ? 'button' : 'div', 'up-it up-' + x.k + (x.overdue ? ' up-over' : ''));
        if (x.note) it.type = 'button';
        var icw = el('span', 'up-ic'), mark = el('i', x.k === 'task' ? 'up-box' : 'up-dot');
        if (x.color && x.k !== 'task') mark.style.background = x.color;
        icw.appendChild(mark); icw.setAttribute('aria-hidden', 'true'); it.appendChild(icw);
        var ti = el('span', 'up-ti', x.title || T('Unbenannt')); ti.title = (x.k === 'task' ? T('Aufgabe') : T('Termin')) + ': ' + (x.title || '') + (x.cal ? ' · ' + x.cal : ''); it.appendChild(ti);
        var tm = x.allday ? (x.k === 'event' ? T('ganztägig') : '') : String(x.start).slice(11, 16);
        if (x.overdue) tm = fDm.format(dd);
        else if (small) tm = dayName(dd).split(',')[0] + (tm && !x.allday ? ' ' + tm : '');
        it.appendChild(el('span', 'up-tm', tm));
        if (x.cal) it.appendChild(el('span', 'up-cal', x.cal));
        if (x.note) it.addEventListener('click', function (e) { e.stopPropagation(); location.hash = '#' + x.note; });
        list.appendChild(it);
      });
      body.appendChild(list);
      if (more) body.appendChild(el('div', 'wg-f', T('und {n} weitere', { n: more })));
      if (data.errors) body.appendChild(el('div', 'wg-sub wg-err', T('{n} {n:Quelle|Quellen} nicht erreichbar', { n: data.errors })));
      return;
    }
    // Diagramm
    var csc = this.schemas && this.schemas[(d.cfg || {}).db];
    body.appendChild(chartSvg(data, { title: d.title || T('Diagramm##Chart'), size: d.size === 's' || d.size === 'l' ? d.size : 'm', accent: COLORS.indexOf(d.accent) >= 0,
      ctx: chartCtx(d.cfg, data, csc && csc.props), cap: chartAggLabel(d.cfg) }));
  };
  WidgetTool.prototype.habit = function (pid, day, on, btn) {
    var self = this, id = S.cur && S.cur.id, tz = '';
    if (!id || !this.block || !this.block.id) return;
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
    btn.disabled = true; btn.classList.toggle('hb-on', on);
    api('POST', '/api/notes/' + id + '/widgets/' + encodeURIComponent(this.block.id) + '/habit' + (tz ? '?tz=' + encodeURIComponent(tz) : ''), { pid: pid, day: day, on: on })
      .then(function (r) { if (r && r.widget) { S.wvals = S.wvals || {}; S.wvals[self.block.id] = r.widget; self.draw(); } })
      .catch(function (err) { btn.disabled = false; btn.classList.toggle('hb-on', !on); HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  };
  // Unterseiten (2.5): Liste (Symbol + Titel) oder Galerie (Karten im Raster). Karten sind Links (/notes#id, Tastatur,
  // Screenreader); Bild je cfg.image - "content" (erstes Bild im Inhalt, z. B. Buchcover) im Hochformat 2:3, "cover"
  // (Titelbild, breite Banner) im Querformat 16:9, "none" ohne Bildflaeche. Fehlt das Bild: ruhige Flaeche mit grossem Symbol.
  function spSrc(u, w) { return /^\/covers\/[a-z0-9-]+\.jpg$/.test(u) ? u + '?w=' + w : thumb(u, w); }
  WidgetTool.prototype.drawSp = function (body, data) {
    var self = this, d = this.data, cfg = d.cfg || {}, gal = cfg.view === 'gallery', im = cfg.image === 'content' || cfg.image === 'none' ? cfg.image : 'cover';
    var items = data.items || [], c = this.card;
    c.classList.add('wg-sp', gal ? 'sp-gal' : 'sp-lst');
    if (this.editable()) {                                // Einrichten auch per Tastatur (die Flaeche besteht fast nur aus Links)
      var gb = el('button', 'sp-cfg'); gb.type = 'button'; var gi = HK.icon && HK.icon('settings', 15); if (gi) gb.appendChild(gi); else gb.textContent = '⚙';
      gb.setAttribute('aria-label', T('Unterseiten einrichten')); gb.title = T('Unterseiten einrichten');
      gb.addEventListener('click', function (e) { e.stopPropagation(); e.preventDefault(); if (!self.panel) self.openPanel(); });
      c.appendChild(gb);
    }
    if (!items.length) {
      var e0 = el('div', 'sp-empty'), ic0 = el('span', 'wg-empty-ic'); ic0.innerHTML = wgIcon('subpages'); e0.appendChild(ic0);
      e0.appendChild(el('div', 'wg-empty-a', T('Noch keine Unterseiten')));
      if (data.can_add && !readOnly() && S.cur) {
        var nb = el('button', 'btn btn-sm sp-new', T('Unterseite anlegen')); nb.type = 'button';
        nb.addEventListener('click', function (e) { e.stopPropagation(); e.preventDefault(); newPage(S.cur.id, undefined, true); });
        e0.appendChild(nb);
      } else e0.appendChild(el('div', 'wg-empty-h', T('Hier erscheinen die Seiten, die unter dieser Seite liegen.')));
      body.appendChild(e0);
      return;
    }
    var ul = el('ul', gal ? 'sp-grid sp-i-' + im : 'sp-list');
    ul.setAttribute('aria-label', d.title || T('Unterseiten'));
    items.forEach(function (x) {
      var li = el('li', 'sp-li'), a = el('a', 'sp-it'), tt = x.title || T('Unbenannt'), isDb = x.kind === 'database';
      a.href = '/notes#' + x.id; a.dataset.id = String(x.id);
      a.addEventListener('click', function (e) {                // in der App oeffnen (Strg/⌘/Mittelklick: neuer Tab wie ueblich)
        if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault(); e.stopPropagation();
        if (S.cur && S.cur.id === x.id) return;
        location.hash = '#' + x.id;
      });
      a.setAttribute('aria-label', isDb ? T('{titel} (Datenbank)', { titel: tt }) : tt);
      if (gal && im !== 'none') {
        var pv = el('span', 'sp-pv');
        if (x.img) { var ig = el('img'); ig.loading = 'lazy'; ig.decoding = 'async'; ig.alt = ''; ig.src = spSrc(x.img, im === 'content' ? 400 : 640); pv.appendChild(ig); }
        else { pv.classList.add('sp-pv-ph'); pv.appendChild(icoNode(x.icon, isDb ? '▦' : '📄', 'sp-ph')); }
        a.appendChild(pv);
      }
      var row = el('span', 'sp-row'), ic = icoNode(x.icon, isDb ? '▦' : '📄', 'sp-ic'); ic.setAttribute('aria-hidden', 'true');
      if (!(gal && im !== 'none' && !x.img)) row.appendChild(ic);       // Platzhalter zeigt das Symbol schon gross
      var tl = el('span', 'sp-t', tt); tl.title = tt; row.appendChild(tl);
      a.appendChild(row); li.appendChild(a); ul.appendChild(li);
    });
    body.appendChild(ul);
    if (data.more) body.appendChild(el('div', 'wg-sub sp-more', T('und {n} weitere', { n: data.more })));
  };
  // Einrichten: Panel unter dem Widget, jede Aenderung zeichnet neu (Vorschau ueber den Server, wo er rechnet)
  WidgetTool.prototype.openPanel = function () {
    var self = this, d = this.data;
    var p = this.panel = el('div', 'wg-panel'); p.setAttribute('role', 'group'); p.setAttribute('aria-label', T('Widget einrichten'));
    // Fix27 #2: in schmalen Spalten (4er-Reihe, Handy-Spalte) ist im Block kein Platz - das Panel geht dann als
    // Seitenleiste auf (Widget bleibt als Live-Vorschau sichtbar und markiert); Esc oder "Fertig" schliesst.
    if (this.w.getBoundingClientRect().width < 420) {
      p.classList.add('wg-panel-float'); p.setAttribute('role', 'dialog'); this.w.classList.add('wg-editing');
      var ph = el('div', 'wg-panel-h'); ph.appendChild(el('span', null, T('Widget einrichten'))); p.appendChild(ph);
      p.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); self.closePanel(); } });
      document.body.appendChild(p);
      // Lage erst NACH dem Befuellen rechnen und bei jeder Aenderung des Inhalts neu (fill, Fenstergroesse): sonst stand
      // das Panel mit der Hoehe des leeren Rahmens an der Widget-Oberkante und wuchs unten aus dem Bild ("Fertig"
      // unerreichbar, Diagramm-Widget in Spalten nicht einzurichten - Widget-Design-Runde 9.11.)
      this.placeFloat = function () {
        if (!p.isConnected || innerWidth <= 640) { p.style.left = p.style.top = p.style.right = p.style.maxHeight = ''; return; }
        var r = self.w.getBoundingClientRect(), pw = p.offsetWidth, left = null;
        if (r.right + 12 + pw <= innerWidth - 8) left = r.right + 12;
        else if (r.left - 12 - pw >= 8) left = r.left - 12 - pw;
        if (left == null) { p.style.left = p.style.top = p.style.right = p.style.maxHeight = ''; return; }   // CSS: rechts oben
        p.style.left = left + 'px'; p.style.right = 'auto'; p.style.maxHeight = (innerHeight - 16) + 'px';
        p.style.top = Math.max(8, Math.min(r.top, innerHeight - p.offsetHeight - 8)) + 'px';
      };
      this.floatRs = function () { if (self.placeFloat) self.placeFloat(); };
      addEventListener('resize', this.floatRs);
      this.floatT = setInterval(function () { if (!self.w.isConnected) self.closePanel(); }, 500);
    } else this.w.appendChild(p);
    this.fill();
    var done = el('button', 'btn wg-done', T('Fertig')); done.type = 'button';
    done.addEventListener('click', function () { self.closePanel(); });
    this.doneBtn = done;
    // schwebend/Blatt: "Fertig" rechts im Kopf, der oben stehen bleibt (Regel 12); inline wie bisher am Ende
    if (p.classList.contains('wg-panel-float')) p.querySelector('.wg-panel-h').appendChild(done); else p.appendChild(done);
    if (this.placeFloat) this.placeFloat();
    // Handy (Blatt unten, Fund 8): Widget nach oben scrollen, damit die Vorschau ueber dem Blatt sichtbar bleibt
    if (!p.classList.contains('wg-panel-float')) {                // inline: Panel ins Bild holen, wenn es unten beginnt (Regel 12)
      var pr = p.getBoundingClientRect(); if (pr.top > innerHeight - 160) try { p.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (e) { p.scrollIntoView(false); }
    }
    if (p.classList.contains('wg-panel-float') && innerWidth <= 640) {
      document.body.classList.add('wg-sheet');
      try { this.w.scrollIntoView({ block: 'start', behavior: 'smooth' }); } catch (e) { this.w.scrollIntoView(); }
    }
    if (p.classList.contains('wg-panel-float')) { var f0 = p.querySelector('input,select,textarea'); if (f0) f0.focus(); }
    void d;
  };
  WidgetTool.prototype.closePanel = function () {
    var fl = this.panel && this.panel.classList.contains('wg-panel-float');
    clearInterval(this.floatT); this.w.classList.remove('wg-editing'); document.body.classList.remove('wg-sheet');
    clearTimeout(this.pvT); this.pvSeq = (this.pvSeq || 0) + 1;   // spaete Vorschau nach "Fertig" nicht mehr uebernehmen (bliebe als pv haengen)
    if (this.floatRs) removeEventListener('resize', this.floatRs); this.floatRs = this.placeFloat = null;
    if (this.panel) this.panel.remove(); this.panel = null; this.pv = null;
    if (fl && !this.w.isConnected) return;
    this.draw(); loadWidgets();
    if (fl) try { this.card.focus(); } catch (e) { /* egal */ }
  };
  WidgetTool.prototype.fill = function () {
    if (!this.panel) return;
    this.fillRows();
    if (this.placeFloat) this.placeFloat();                // Hoehe hat sich geaendert (z. B. Datenbank gewaehlt)
  };
  WidgetTool.prototype.fillRows = function () {
    var self = this, d = this.data, cfg = d.cfg, p = this.panel;
    [].slice.call(p.querySelectorAll('.wg-row')).forEach(function (x) { x.remove(); });
    var at = p.querySelector(':scope > .wg-done');      // schwebend steht "Fertig" im Kopf: Zeilen dann ans Ende
    function row(label, input) { var r = el('label', 'wg-row'); r.appendChild(el('span', 'wg-l', label)); r.appendChild(input); p.insertBefore(r, at); return input; }
    function set(k, v, top) { if (top) d[k] = v; else cfg[k] = v; self.changed(); self.update(); }
    function sel(label, opts, cur, fn) {
      var s = el('select', 'flt-val');
      opts.forEach(function (o) { var x = el('option', null, o[1]); x.value = o[0]; if (String(cur == null ? '' : cur) === String(o[0])) x.selected = true; s.appendChild(x); });
      s.addEventListener('change', function () { fn(s.value); });
      return row(label, s);
    }
    function inp(label, type, cur, fn, attrs) {
      var i = el('input', 'flt-val'); i.type = type; i.value = cur == null ? '' : String(cur);
      Object.keys(attrs || {}).forEach(function (k) { i.setAttribute(k, attrs[k]); });
      i.addEventListener(type === 'checkbox' ? 'change' : 'input', function () { fn(type === 'checkbox' ? i.checked : i.value); });
      if (type === 'checkbox') i.checked = !!cur;
      return row(label, i);
    }
    inp(T('Titel'), 'text', d.title || '', function (v) { if (v.trim()) d.title = v.slice(0, 80); else delete d.title; self.changed(); self.update(); }, { maxlength: '80' });
    var spk = d.kind === 'subpages';
    sel(spk ? T('Kartengröße') : T('Größe'), [['s', T('Klein')], ['m', T('Mittel')], ['l', T('Groß')]], d.size || 'm', function (v) { set('size', v, true); });
    sel(T('Rahmen'), [['card', T('Karte')], ['plain', T('Ohne Rahmen')]], d.style || (spk ? 'plain' : 'card'), function (v) { set('style', v, true); });   // Fund 26: nicht "Darstellung" (= Diagrammart)
    if (!spk) sel(T('Farbe'), [['', T('Standard')]].concat(COLORS.map(function (c) { return [c, COLOR_NAMES[c]]; })), d.accent || '', function (v) { if (v) d.accent = v; else delete d.accent; self.changed(); self.update(); });
    var k = d.kind;
    if (k === 'clock') {
      var zones = [];
      try { zones = Intl.supportedValuesOf ? Intl.supportedValuesOf('timeZone') : []; } catch (e) { zones = []; }
      if (zones.length) sel(T('Zeitzone'), [['', T('Wie beim Betrachter')]].concat(zones.map(function (z) { return [z, z.replace(/_/g, ' ')]; })), cfg.tz, function (v) { set('tz', v); });
      else inp(T('Zeitzone'), 'text', cfg.tz, function (v) { set('tz', v.trim()); }, { placeholder: 'Europe/Berlin' });
      inp(T('24 Stunden'), 'checkbox', cfg.h24 !== false, function (v) { set('h24', v); });
      inp(T('Sekunden'), 'checkbox', cfg.sec, function (v) { set('sec', v); });
      inp(T('Analog'), 'checkbox', cfg.analog, function (v) { set('analog', v); });
      return;
    }
    if (k === 'countdown') {
      inp(T('Datum'), 'date', cfg.date, function (v) { set('date', v); });
      inp(T('Uhrzeit (optional)'), 'time', cfg.time, function (v) { set('time', v); });
      sel(T('Richtung'), [['until', T('Bis zum Datum')], ['since', T('Seit dem Datum')]], cfg.dir, function (v) { set('dir', v); });
      sel(T('Einheit'), [['days', T('Tage')], ['auto', T('Automatisch (unter einem Tag Std./Min.)')]], cfg.unit, function (v) { set('unit', v); });
      return;
    }
    if (k === 'weather') {                              // 2.5 Paket 4: Ort ueber die Ortssuche des Servers (nie Open-Meteo direkt)
      var qi = el('input', 'flt-val'); qi.type = 'search'; qi.placeholder = T('Ort suchen …'); qi.value = cfg.place || ''; qi.maxLength = 80;
      var hits = el('div', 'wx-hits'); hits.setAttribute('role', 'listbox');
      var go = function () {
        var q = qi.value.trim(); if (q.length < 2) return;
        hits.textContent = '…';
        api('GET', '/api/widgets/geocode?q=' + encodeURIComponent(q)).then(function (r) {
          hits.textContent = '';
          (r.results || []).forEach(function (x) {
            var b = el('button', 'menu-item', x.name + (x.admin && x.admin !== x.name ? ', ' + x.admin : '') + (x.country ? ' (' + x.country + ')' : '')); b.type = 'button';
            b.addEventListener('click', function () { cfg.place = x.name; cfg.lat = x.lat; cfg.lon = x.lon; qi.value = x.name; hits.textContent = ''; self.changed(); self.fill(); self.update(); });
            hits.appendChild(b);
          });
          if (!(r.results || []).length) hits.textContent = T('Kein Ort gefunden');
        }).catch(function (err) {
          hits.textContent = err && err.status === 409 ? WG_ERR.disabled : err && err.status === 429 ? T('Zu viele Anfragen – bitte kurz warten.') : T('Ortssuche nicht erreichbar');
        });
      };
      qi.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); go(); } });
      var sb = el('button', 'btn btn-sm', T('Suchen')); sb.type = 'button'; sb.addEventListener('click', go);
      var wq = el('span', 'wx-q'); wq.appendChild(qi); wq.appendChild(sb);
      row(T('Ort'), wq); p.insertBefore(hits, at);
      inp(T('Breite'), 'number', cfg.lat, function (v) { cfg.lat = v === '' ? null : Math.max(-90, Math.min(90, +v)); self.changed(); self.update(); }, { step: '0.01', min: '-90', max: '90' });
      inp(T('Länge'), 'number', cfg.lon, function (v) { cfg.lon = v === '' ? null : Math.max(-180, Math.min(180, +v)); self.changed(); self.update(); }, { step: '0.01', min: '-180', max: '180' });
      sel(T('Einheiten'), [['metric', '°C, km/h'], ['imperial', '°F, mph']], cfg.units, function (v) { set('units', v); });
      sel(T('Tage'), [0, 1, 2, 3, 4, 5, 6, 7].map(function (n) { return [n, n ? T('Heute + {n}', { n: n }) : T('Nur heute')]; }), cfg.days == null ? 5 : cfg.days, function (v) { set('days', +v); });
      p.insertBefore(el('div', 'wg-row wg-note', T('Die Daten holt der Saga-Server bei Open-Meteo (Koordinaten auf etwa 1 km gerundet).')), at);
      return;
    }
    if (k === 'subpages') {
      sel(T('Ansicht'), [['list', T('Liste')], ['gallery', T('Galerie')]], cfg.view || 'list', function (v) { set('view', v); self.fill(); });
      if (cfg.view === 'gallery') sel(T('Kartenbild'), [['cover', T('Titelbild der Seite')], ['content', T('Erstes Bild im Inhalt')], ['none', T('Kein Bild')]], cfg.image || 'cover', function (v) { set('image', v); });
      p.insertBefore(el('div', 'wg-row wg-note', T('Zeigt die Seiten direkt unter dieser Seite in der Reihenfolge des Seitenbaums – jede Person nur die, die sie sehen darf.')), at);
      return;
    }
    if (k === 'reading') {
      sel(T('Anzeigen'), [['current', T('Gerade am Lesen')], ['goal', T('Leseziel')], ['streak', T('Lesesträhne')]], cfg.show || 'current', function (v) { set('show', v); self.fill(); });
      if ((cfg.show || 'current') === 'current') sel(T('Höchstens'), [1, 2, 3, 4, 5].map(function (n) { return [n, T('{n} {n:Buch|Bücher}', { n: n })]; }), cfg.limit || 3, function (v) { set('limit', +v); });
      p.insertBefore(el('div', 'wg-row wg-note', T('Jede Person sieht ihre eigene BookOrbit-Leseliste – auch auf geteilten Seiten. Auf veröffentlichten Seiten erscheint das Widget nicht.')), at);
      return;
    }
    if (k === 'upcoming') {
      sel(T('Zeitraum'), [1, 3, 7, 14].map(function (n) { return [n, T('{n} {n:Tag|Tage}', { n: n })]; }), cfg.days || 7, function (v) { set('days', +v); });
      inp(T('Termine aus meinen Kalendern'), 'checkbox', cfg.cal !== false, function (v) { set('cal', v); });
      inp(T('Meine Saga-Aufgaben'), 'checkbox', cfg.tasks !== false, function (v) { set('tasks', v); });
      inp(T('Überfälliges zeigen'), 'checkbox', cfg.overdue !== false, function (v) { set('overdue', v); });
      sel(T('Höchstens'), [5, 10, 15, 20, 30].map(function (n) { return [n, String(n)]; }), cfg.limit || 10, function (v) { set('limit', +v); });
      if (!(S.cur && remoteId(S.cur.id))) {
        var udbs = (S.pages || []).concat(S.shared || []).filter(function (x) { return x.kind === 'database' && !remoteId(x.id) && !x.archived; });
        (cfg.dbs || []).forEach(function (src, i) {
          var sc0 = self.schemas[src.db];
          if (!sc0) { self.schemas[src.db] = 'load'; api('GET', '/api/notes/' + src.db + '/rows?limit=1').then(function (r) { self.schemas[src.db] = r.schema || { props: [] }; if (self.panel) self.fill(); }).catch(function () { self.schemas[src.db] = { props: [] }; }); }
          var dname = (udbs.find(function (x) { return x.id === src.db; }) || {}).title || T('Datenbank ohne Zugriff');
          var dps = sc0 && sc0 !== 'load' ? (sc0.props || []).filter(function (x) { return x.type === 'date' || x.type === 'created' || x.type === 'edited'; }) : [];
          sel('🗃️ ' + dname, [['', T('– Datum wählen –')]].concat(dps.map(function (x) { return [x.id, x.name]; })).concat([['-', '✕ ' + T('Entfernen')]]), src.date, function (v) {
            if (v === '-') cfg.dbs.splice(i, 1); else src.date = v; self.changed(); self.fill(); self.update();
          });
          if (sc0 && sc0 !== 'load' && (sc0.props || []).some(function (x) { return x.type === 'person'; }))
            inp(T('Nur mir zugewiesene'), 'checkbox', !!src.mine, function (v) { if (v) src.mine = true; else delete src.mine; self.changed(); self.update(); });
        });
        if ((cfg.dbs || []).length < 5) sel(T('Datenbank hinzufügen'), [['', T('– wählen –')]].concat(udbs.map(function (x) { return [x.id, (ti(x.icon) || '🗃️') + ' ' + label(x)]; })), '', function (v) {
          if (!v) return; cfg.dbs = (cfg.dbs || []).concat([{ db: +v, view: '', date: '' }]); self.changed(); self.fill();
        });
      }
      p.insertBefore(el('div', 'wg-row wg-note', T('Jede Person sieht ihre eigenen Termine und Aufgaben – auch auf geteilten Seiten. Datenbanken nur mit eigenen Rechten.')), at);
      return;
    }
    if (k === 'progress' || k === 'quote') {
      sel(T('Quelle'), [['fixed', k === 'quote' ? T('Eigene Texte') : T('Feste Zahlen')], ['db', T('Datenbank')]].concat(k === 'progress' ? [['tasks', T('Saga-Aufgaben')]] : []), cfg.src, function (v) {
        d.cfg = v === 'tasks' ? {} : Object.assign(v === 'db' ? { src: 'db', db: null, view: '', prop: '' } : wgDefaults(k), k === 'quote' ? { pick: cfg.pick || 'daily' } : {}, v === 'db' && k === 'progress' ? { mode: 'checked' } : {});
        d.cfg.src = v; self.changed(); self.fill(); self.update();
      });
    }
    // fix27 E3: Saga-Aufgaben der betrachtenden Person (Server rechnet)
    if (k === 'metric') {
      sel(T('Quelle'), [['db', T('Datenbank')], ['tasks', T('Saga-Aufgaben')]], cfg.src === 'tasks' ? 'tasks' : 'db', function (v) {
        d.cfg = v === 'tasks' ? { src: 'tasks', agg: 'open', fmt: 'num' } : wgDefaults('metric'); self.changed(); self.fill(); self.update();
      });
    }
    if ((k === 'metric' || k === 'progress') && cfg.src === 'tasks') {
      if (k === 'metric') sel(T('Zählen'), [['open', T('Offene Aufgaben')], ['due_today', T('Heute fällig')], ['overdue', T('Überfällig')], ['done_week', T('Diese Woche erledigt')]], cfg.agg, function (v) { set('agg', v); });
      inp(T('Mit Aufgabenquellen (Datenbanken)'), 'checkbox', cfg.include_sources !== false, function (v) { if (v) delete cfg.include_sources; else cfg.include_sources = false; self.changed(); self.update(); });
      p.insertBefore(el('div', 'wg-row wg-note', k === 'progress' ? T('Erledigt diese Woche von allen, die diese Woche fällig sind – jede Person sieht ihre eigenen Aufgaben.') : T('Jede Person sieht ihre eigenen Aufgaben.')), at);
      return;
    }
    if (k === 'progress' && cfg.src !== 'db') {
      inp(T('Wert'), 'number', cfg.value, function (v) { set('value', v === '' ? 0 : +v); }, { step: 'any' });
      inp(T('Maximum'), 'number', cfg.max, function (v) { set('max', +v > 0 ? +v : 100); }, { step: 'any', min: '0' });
      return;
    }
    if (k === 'quote' && cfg.src !== 'db') {
      var ta = el('textarea', 'flt-val wg-items'); ta.rows = 4; ta.value = (cfg.items || []).join('\n'); ta.placeholder = T('Ein Zitat je Zeile');
      var cnt = el('div', 'wg-row wg-cnt'), count = function () {      // Fund 15: Laenge sichtbar statt stiller Kuerzung
        var mx = ta.value.split('\n').reduce(function (a, x) { return Math.max(a, x.trim().length); }, 0);
        cnt.textContent = T('Längstes Zitat: {n} / {max} Zeichen', { n: mx, max: 300 }); cnt.classList.toggle('wg-err', mx > 300);
      };
      ta.addEventListener('input', function () { count(); set('items', ta.value.split('\n').map(function (x) { return x.trim().slice(0, 300); }).filter(Boolean).slice(0, 20)); });
      row(T('Zitate'), ta); p.insertBefore(cnt, at); count();
      p.insertBefore(el('div', 'wg-row wg-note', T('Quelle am Ende mit Gedankenstrich, z. B. „… – Seneca“.')), at);
      sel(T('Auswahl'), [['daily', T('Jeden Tag ein anderes')], ['open', T('Bei jedem Öffnen zufällig')]], cfg.pick, function (v) { set('pick', v); });
      return;
    }
    // Quelle Datenbank (Fortschritt, Kennzahl, Zitat)
    if (S.cur && remoteId(S.cur.id)) { p.insertBefore(el('div', 'wg-row wg-note', T('Datenquelle nur auf dem Ursprungsserver einstellbar')), at); return; }
    var dbs = (S.pages || []).concat(S.shared || []).filter(function (x) { return x.kind === 'database' && !remoteId(x.id) && !x.archived; });
    var dsel = sel(T('Datenbank'), [['', dbs.length ? T('– wählen –') : T('noch keine Datenbank')]].concat(dbs.map(function (x) { return [x.id, (ti(x.icon) || '🗃️') + ' ' + label(x)]; })),
      cfg.db, function (v) {
        cfg.db = v ? +v : null; cfg.view = ''; cfg.prop = '';
        if (k === 'habit') { cfg.date = ''; cfg.habits = []; } if (k === 'chart') { cfg.x = ''; delete cfg.y; delete cfg.series; delete cfg.bucket; delete cfg.status; }
        self.changed(); self.fill(); self.update(); });
    if (cfg.db && !dbs.some(function (x) { return x.id === cfg.db; })) {                   // gespeicherte Quelle, die ich nicht sehe: nie ihren Namen
      var o0 = el('option', null, T('Datenbank ohne Zugriff')); o0.value = String(cfg.db); o0.selected = true; dsel.appendChild(o0);
    }
    if (!cfg.db) return;
    var sc = this.schemas[cfg.db];
    if (!sc) {
      this.schemas[cfg.db] = 'load';
      api('GET', '/api/notes/' + cfg.db + '/rows?limit=1').then(function (r) { self.schemas[cfg.db] = r.schema || { props: [] }; if (self.panel) self.fill(); })
        .catch(function () { self.schemas[cfg.db] = { props: [], views: [] }; if (self.panel) self.fill(); });
      return;
    }
    if (sc === 'load') return;
    var props = Array.isArray(sc.props) ? sc.props : [], views = Array.isArray(sc.views) ? sc.views : [];
    sel(T('Ansicht'), [['', T('Erste Ansicht')]].concat(views.map(function (v) { return [v.id, v.name || T('Ansicht')]; })), cfg.view, function (v) { set('view', v); });
    if (k === 'habit') {
      var dates = props.filter(function (x) { return x.type === 'date'; }), cbs = props.filter(function (x) { return x.type === 'checkbox'; });
      sel(T('Datum aus'), [['', T('– wählen –')]].concat(dates.map(function (x) { return [x.id, x.name]; })), cfg.date, function (v) { set('date', v); });
      var hl = el('div', 'wg-habits');
      cbs.forEach(function (x) {
        var l = el('label', 'vs-check'), c = el('input'); c.type = 'checkbox'; c.checked = (cfg.habits || []).indexOf(x.id) >= 0;
        c.disabled = !c.checked && (cfg.habits || []).length >= 6;
        c.addEventListener('change', function () {
          var hs = (cfg.habits || []).filter(function (y) { return y !== x.id; }); if (c.checked) hs.push(x.id);
          cfg.habits = hs.slice(0, 6); self.changed(); self.fill(); self.update();
        });
        l.appendChild(c); l.appendChild(el('span', null, x.name)); hl.appendChild(l);
      });
      if (!cbs.length) hl.appendChild(el('span', 'wg-note', T('Die Datenbank braucht Häkchen-Eigenschaften (eine je Gewohnheit).')));
      row(T('Gewohnheiten'), hl);
      sel(T('Zeitraum'), [[7, T('7 Tage')], [14, T('14 Tage')], [30, T('30 Tage')]], cfg.range || 7, function (v) { set('range', +v); });
      sel(T('Ziel je Woche'), [['', T('kein Ziel')]].concat([1, 2, 3, 4, 5, 6, 7].map(function (n) { return [n, T('{n} {n:Tag|Tage}', { n: n })]; })), cfg.goal || '', function (v) { if (v) cfg.goal = +v; else delete cfg.goal; self.changed(); self.update(); });
      return;
    }
    if (k === 'chart') {
      var crow = function (lbl, type, val, fn, attrs) { return inp(lbl, type, val, fn, attrs); };
      var csel = function (lbl, opts, val, fn) { return sel(lbl, opts, val, fn); };
      chartSpecRows(crow, csel, cfg, props, sc.title_name || T('Name'), function (redraw) { self.changed(); if (redraw) self.fill(); self.update(); });
      return;
    }
    var byType = function (types) { return props.filter(function (x) { return types.indexOf(x.type) >= 0; }).map(function (x) { return [x.id, x.name || x.id]; }); };
    if (k === 'progress') {
      sel(T('Fortschritt aus'), [['checked', T('Anteil angehakt')], ['sum', T('Summe einer Zahl bis zum Ziel')]], cfg.mode, function (v) { cfg.mode = v; cfg.prop = ''; self.changed(); self.fill(); self.update(); });
      sel(T('Eigenschaft'), [['', T('– wählen –')]].concat(byType(cfg.mode === 'sum' ? ['number', 'calc'] : ['checkbox'])), cfg.prop, function (v) { set('prop', v); });
      if (cfg.mode === 'sum') inp(T('Ziel##Goal'), 'number', cfg.goal, function (v) { if (+v > 0) cfg.goal = +v; else delete cfg.goal; self.changed(); self.update(); }, { step: 'any', min: '0' });
      return;
    }
    if (k === 'metric') {
      sel(T('Rechenart'), [['count', T('Anzahl')], ['sum', T('Summe')], ['avg', T('Durchschnitt')], ['min', T('Min')], ['max', T('Max')], ['pct_checked', T('% angehakt')]], cfg.agg, function (v) {
        cfg.agg = v; cfg.prop = ''; self.changed(); self.fill(); self.update(); });
      if (cfg.agg !== 'count') sel(T('Eigenschaft'), [['', T('– wählen –')]].concat(byType(cfg.agg === 'pct_checked' ? ['checkbox'] : ['number', 'calc'])), cfg.prop, function (v) { set('prop', v); });
      if (cfg.agg !== 'pct_checked') sel(T('Format'), [['num', T('Zahl')], ['pct', T('Prozent')], ['eur', T('Euro')]], cfg.fmt, function (v) { set('fmt', v); });
      inp(T('Ziel (optional)'), 'number', cfg.goal, function (v) { if (v !== '' && isFinite(+v)) cfg.goal = +v; else delete cfg.goal; self.changed(); self.update(); }, { step: 'any' });
      return;
    }
    sel(T('Text aus'), [['', T('Name')]].concat(byType(['text', 'url', 'email', 'phone', 'number'])), cfg.prop, function (v) { set('prop', v); });
    sel(T('Auswahl'), [['daily', T('Jeden Tag ein anderes')], ['open', T('Bei jedem Öffnen zufällig')]], cfg.pick, function (v) { set('pick', v); });
  };
  // Vorschau: Server-Werte fuer den ungespeicherten Stand (verzoegert, nur das letzte Ergebnis zaehlt)
  WidgetTool.prototype.update = function () {
    var self = this;
    this.draw();
    if (!wgServer(this.data) || !S.cur) return;
    clearTimeout(this.pvT);
    this.pvT = setTimeout(function () {
      var seq = self.pvSeq = (self.pvSeq || 0) + 1, tz = '';
      try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
      api('POST', '/api/notes/' + S.cur.id + '/widgets/preview' + (tz ? '?tz=' + encodeURIComponent(tz) : ''), { block: { id: self.block && self.block.id, type: 'widget', data: self.data } })
        .then(function (r) { if (seq === self.pvSeq && r && r.widget) { self.pv = r.widget; self.draw(); } })
        .catch(function () { if (seq === self.pvSeq) { self.pv = { error: 'bad_cfg' }; self.draw(); } });
    }, 350);
  };
  WidgetTool.prototype.save = function () { return JSON.parse(JSON.stringify(this.data)); };
  // Werte der Seite laden (beim Oeffnen, nach dem Speichern, alle 60 s solange sichtbar)
  function loadWidgets() {
    var mine = [];
    WG.forEach(function (x) { if (!x.w || !x.w.isConnected) WG.delete(x); else if (wgServer(x.data)) mine.push(x); });
    if (!S.cur || !mine.length) return Promise.resolve();
    var id = S.cur.id, tz = '';
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
    return api('GET', '/api/notes/' + id + '/widgets' + (tz ? '?tz=' + encodeURIComponent(tz) : '')).then(function (r) {
      if (!S.cur || S.cur.id !== id) return;
      S.wvals = (r && r.widgets) || {}; S.wUnsupported = !!(r && r.unsupported); S.wUnsupported2 = !!(r && (r.unsupported || r.unsupported2)); S.wMissing = false;
      S.wUnsupportedKinds = r && Array.isArray(r.unsupported_kinds) ? r.unsupported_kinds : [];
      mine.forEach(function (x) { if (!x.panel) x.draw(); });
    }).catch(function (err) {
      if (!S.cur || S.cur.id !== id) return;
      if (err.status === 404 && !remoteId(id)) { S.wMissing = true; mine.forEach(function (x) { if (!x.panel) x.draw(); }); }
    });
  }
  function wgSoon() { clearTimeout(S.wgT); S.wgT = setTimeout(loadWidgets, 300); }
  // Unterseiten (2.5): Baum neu geladen (angelegt, umbenannt, verschoben, geloescht - auch von anderen) -> Werte neu holen
  function wgTree() { var any = false; WG.forEach(function (x) { if (x.data && x.data.kind === 'subpages' && x.w && x.w.isConnected) any = true; }); if (any) wgSoon(); }
  document.addEventListener('hk-page-open', function () { S.wvals = {}; S.wUnsupported = false; S.wMissing = false; });
  document.addEventListener('hk-page-ready', function () { loadWidgets(); });
  setInterval(function () { if (!document.hidden && S.cur) loadWidgets(); }, 60000);

  // Block "Kalender": Termine der verbundenen externen Kalender - Monat oder Liste (naechste 14 Tage, wie in der App)
  function CalendarTool(o) {
    var d = (o && o.data) || {};
    this.block = o && o.block; this.view = d.view === 'list' ? 'list' : 'month'; this.days = Math.max(1, Math.min(62, +d.days || 14));
  }
  CalendarTool.toolbox = { title: T('Kalender'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>' };
  CalendarTool.prototype.render = function () { this.w = el('div', 'embed-cal'); isolate(this.w); this.draw(); return this.w; };
  // Aufgaben, Kalender, Immich gehoeren dem Konto, das die Seite anschaut - auf fremden Seiten nie zeigen (weder meine noch die des Eigentuemers)
  function ownerOnly(w, what) {
    w.textContent = ''; w.classList.add('owner-only');
    w.appendChild(el('span', 'owner-only-t', what + ' · ' + T('Nur für den Eigentümer sichtbar')));
  }
  CalendarTool.prototype.draw = function () {
    var self = this, w = this.w; w.textContent = '';
    if (foreign()) { ownerOnly(w, '🗓 ' + T('Kalender')); return; }
    var sw = el('div', 'cal-mode');                                   // Umschalter beim Ueberfahren (wie bei Spalten)
    [['month', '▦ ' + T('Monat')], ['list', '☰ ' + T('Liste')]].forEach(function (m) {
      var b = el('button', 'cal-mode-b' + (self.view === m[0] ? ' on' : ''), m[1]); b.type = 'button';
      b.addEventListener('click', function () {
        if (self.view === m[0]) return; self.view = m[0]; self.draw();
        if (self.block && self.block.dispatchChange) self.block.dispatchChange(); else { S.dirtyBody = true; schedule(); }
      });
      sw.appendChild(b);
    });
    w.appendChild(sw);
    var box = el('div'); w.appendChild(box);
    if (!window.HKCal) { box.textContent = T('Kalender nicht verfügbar'); return; }
    if (this.view === 'list') HKCal.agenda(box, { days: this.days }); else HKCal.month(box);
  };
  CalendarTool.prototype.save = function () { return { view: this.view, days: this.days }; };

  // "/Bild aus Immich": oeffnet die Auswahl und ersetzt sich durch einen normalen Bild-Block (Abbruch -> Block weg)
  function ImmichTool(o) { this.api = o.api; }
  ImmichTool.toolbox = { title: T('Bild aus Immich'), icon: '<svg width="17" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="12" cy="12" r="3.2"/><path d="M8 5l1.5-2h5L16 5"/></svg>' };
  ImmichTool.prototype.render = function () {
    if (foreign()) { this.w = el('div', 'imm-placeholder'); ownerOnly(this.w, '📷 Immich'); return this.w; }
    var self = this; this.w = el('div', 'imm-placeholder', '📷 ' + T('Bild aus Immich wählen …'));
    this.w.addEventListener('click', function () { self.open(); });
    setTimeout(function () { self.open(); }, 0);
    return this.w;
  };
  ImmichTool.prototype.index = function () {
    for (var i = 0, n = this.api.blocks.getBlocksCount(); i < n; i++) { var b = this.api.blocks.getBlockByIndex(i); if (b && b.holder && b.holder.contains(this.w)) return i; }
    return -1;
  };
  ImmichTool.prototype.open = function () {
    var self = this; if (!HK.immichPick || this.opening) return; this.opening = true;
    HK.immichPick(function (url, name) {
      var i = self.index(); if (i < 0) return;
      self.api.blocks.insert('image', { file: { url: url }, caption: '', withBorder: false, withBackground: false, stretched: false }, {}, i, true);
      self.api.blocks.delete(i + 1);
    }, function () { self.opening = false; var i = self.index(); if (i >= 0) self.api.blocks.delete(i); });
  };
  ImmichTool.prototype.save = function () { return {}; };
  ImmichTool.prototype.validate = function () { return false; };     // Platzhalter nie mitspeichern

  // "/Nextcloud-Datei" (2.3): Verweis auf eine Datei/einen Ordner im EIGENEN Nextcloud. Vorschau und Download laufen ueber
  // Saga mit dem Konto der Person, die den Block eingefuegt hat (author - setzt der Server). Schalter "veroeffentlichte
  // Seite" / "verbundene Server" (Standard aus) nur fuer diese Person. Fremde Bloecke lassen sich nicht in andere Seiten
  // kopieren (der Server wuerde das Speichern ablehnen) - sie fallen beim Speichern mit einem Hinweis weg.
  function ncKeys(data) {
    var keys = {};
    (function walk(bs) {
      (Array.isArray(bs) ? bs : []).forEach(function (b) {
        if (!b || typeof b !== 'object') return;
        var d = b.data || {};
        if (b.type === 'nextcloud') keys[ncKey(d)] = true;
        if (Array.isArray(d.blocks)) walk(d.blocks);
        if (Array.isArray(d.cols)) d.cols.forEach(function (c) { walk(c && c.blocks); });
      });
    })(data && data.blocks);
    return keys;
  }
  function ncKey(d) { return [d.author || '', d.inst || '', d.fileid || ''].join('|'); }
  function ncStatus() {
    var id = S.cur && S.cur.id;
    if (!id) return Promise.resolve({ items: [] });
    if (!S.ncStat || S.ncStat.id !== id || Date.now() - S.ncStat.t > 60000)
      S.ncStat = { id: id, t: Date.now(), p: api('GET', '/api/notes/' + id + '/nc').catch(function () { return { items: [], failed: true }; }) };
    return S.ncStat.p;
  }
  function decodeHtml(s) { var t = document.createElement('textarea'); t.innerHTML = String(s || ''); return t.value; }
  function NextcloudTool(o) {
    this.api = o.api; this.block = o.block; this.ro = !!o.readOnly;
    var d = o.data || {}; this.data = {};
    var self = this;
    ['inst', 'fileid', 'kind', 'name', 'mime', 'size', 'mtime', 'author', 'public', 'fed', 'sig'].forEach(function (k) { if (d[k] !== undefined) self.data[k] = d[k]; });
  }
  NextcloudTool.toolbox = { title: T('Nextcloud-Datei'), icon: '<svg width="18" height="14" viewBox="0 0 24 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 16h11a4 4 0 0 0 .6-7.95A6 6 0 0 0 7.2 7 4.5 4.5 0 0 0 7 16z"/></svg>' };
  NextcloudTool.isReadOnlySupported = true;
  NextcloudTool.prototype.render = function () { this.w = el('div', 'nc-block'); isolate(this.w); this.draw(); return this.w; };
  NextcloudTool.prototype.changed = function () { if (this.block && this.block.dispatchChange) this.block.dispatchChange(); else { S.dirtyBody = true; schedule(); } };
  NextcloudTool.prototype.index = function () {
    for (var i = 0, n = this.api.blocks.getBlocksCount(); i < n; i++) { var b = this.api.blocks.getBlockByIndex(i); if (b && b.holder && b.holder.contains(this.w)) return i; }
    return -1;
  };
  NextcloudTool.prototype.open = function () {
    var self = this; if (!HK.nc || this.opening) return; this.opening = true;
    HK.nc.pick(function (r) {
      self.opening = false;
      if (r.mode === 'copy') {                          // Kopie: normaler Bild-/Datei-Block (folgt den Saga-Rechten)
        var i = self.index(); if (i < 0) return;
        if (r.image) self.api.blocks.insert('image', { file: { url: r.file.url }, caption: '', withBorder: false, withBackground: false, stretched: false }, {}, i, true);
        else self.api.blocks.insert('attaches', { file: { url: r.file.url, name: r.file.name, size: r.file.size, extension: r.file.extension }, title: r.file.name }, {}, i, true);
        self.api.blocks.delete(i + 1); return;
      }
      HK.nc.info().then(function (s) {
        self.data = r.block; self.data.author = s.me; S.ncKeys = S.ncKeys || {}; S.ncKeys[ncKey(self.data)] = true;
        S.ncStat = null; self.draw(); self.changed();
      });
    }, function () { self.opening = false; if (!self.data.fileid) { var i = self.index(); if (i >= 0) self.api.blocks.delete(i); } },
    // Seite einer anderen Saga-Instanz: nur "Als Kopie" (ein Verweis liefe ueber ein Konto, das der Server dort nicht kennt)
    { note: foreign() ? S.cur.id : null, link: !(S.cur && remoteId(S.cur.id)) });
  };
  NextcloudTool.prototype.draw = function () {
    var self = this, w = this.w, d = this.data; w.textContent = '';
    var remote = !!S.cur && remoteId(S.cur.id);
    if (!d.fileid) {
      if (this.ro) return;
      var ph = el('button', 'nc-empty', '☁ ' + T('Datei aus Nextcloud wählen …')); ph.type = 'button';
      ph.addEventListener('click', function () { self.open(); }); w.appendChild(ph);
      setTimeout(function () { self.open(); }, 0); return;
    }
    var name = decodeHtml(d.name) || T('Nextcloud-Datei');
    var nid = S.cur ? S.cur.id : 0;
    var base = '/api/notes/' + nid + '/nc/' + encodeURIComponent(d.fileid) + '?a=' + encodeURIComponent(d.author || '');
    var card = el('div', 'nc-cardb'); w.appendChild(card);
    var top = el('div', 'nc-top'); card.appendChild(top);
    top.appendChild(el('span', 'nc-ic', HK.nc ? HK.nc.icon(d) : '📄'));
    var tx = el('div', 'nc-tx'); top.appendChild(tx);
    tx.appendChild(el('span', 'nc-name', name));
    var meta = el('span', 'nc-meta', [d.kind === 'folder' ? T('Ordner') : (HK.nc ? HK.nc.size(d.size) : ''), 'Nextcloud'].filter(Boolean).join(' · '));
    tx.appendChild(meta);
    var acts = el('div', 'nc-acts'); top.appendChild(acts);
    var media = el('div', 'nc-media'); card.appendChild(media);
    var note = el('p', 'nc-note'); note.hidden = true; card.appendChild(note);
    // eben eingefuegt (noch ohne Signatur): der Server kennt den Block erst nach dem Speichern - kurz nachfragen
    var fresh = !d.sig && !remote;
    function retry() {
      if (!fresh || (self.tries = (self.tries || 0) + 1) > 8 || !document.contains(w)) return false;
      note.hidden = false; note.textContent = T('Lade …');
      setTimeout(function () { if (S.ncStat && S.ncStat.id === nid) S.ncStat = null; self.draw(); }, 1500);
      return true;
    }
    function unavailable(txt) { if (retry()) return; media.textContent = ''; note.hidden = false; note.textContent = txt; card.classList.add('off'); acts.querySelectorAll('.nc-dl').forEach(function (a) { a.remove(); }); }
    if (d.kind !== 'folder') {
      var dl = el('a', 'btn nc-dl', T('Herunterladen')); dl.href = base + '&dl=1'; dl.setAttribute('download', name); acts.appendChild(dl);
    }
    if (/^https?:\/\/[^\s"<>]+$/.test(d.inst || '') && !remote) {
      var op = el('a', 'btn nc-open', T('In Nextcloud öffnen') + ' ↗'); op.href = d.inst.replace(/\/$/, '') + '/f/' + encodeURIComponent(d.fileid);
      op.target = '_blank'; op.rel = 'noopener noreferrer'; acts.appendChild(op);
    }
    ncStatus().then(function (st) {
      var it = (st.items || []).filter(function (x) { return x.fileid === String(d.fileid) && (x.author === d.author || remote); })[0];
      if (st.failed && !it) { if (remote) unavailable(T('Nur auf dem Server der Seite sichtbar (Freigabe für verbundene Server ist aus).')); return; }
      if (!it || !it.ok) {
        unavailable(remote ? T('Nur auf dem Server der Seite sichtbar (Freigabe für verbundene Server ist aus).')
          : T('Nicht verfügbar – Verknüpfung getrennt, kein Zugriff mehr oder Datei gelöscht.'));
        return;
      }
      if (it.name && it.name !== name) tx.firstChild.textContent = it.name;
      meta.textContent = [it.dir ? T('Ordner') : HK.nc.size(it.size), it.mtime ? new Date(it.mtime * 1000).toLocaleDateString() : '', 'Nextcloud'].filter(Boolean).join(' · ');
      if (it.dir) {
        var ul = el('ul', 'nc-entries');
        (it.entries || []).forEach(function (e) { ul.appendChild(el('li', null, (e.dir ? '📁 ' : '📄 ') + e.name)); });
        if (!(it.entries || []).length) ul.appendChild(el('li', 'nc-meta', T('Leerer Ordner')));
        media.appendChild(ul);
      } else if (d.kind === 'image' || it.preview) {
        var img = el('img', d.kind === 'image' ? 'nc-img' : 'nc-prev'); img.alt = name; img.loading = 'lazy';
        img.src = base + '&w=' + (d.kind === 'image' ? 1280 : 320);
        img.addEventListener('error', function () { img.remove(); retry(); });
        if (d.kind === 'image') img.addEventListener('click', function () { window.open(base + '&w=2000', '_blank', 'noopener'); });
        media.appendChild(img);
      }
    });
    // Nur die Person, die den Block eingefuegt hat: Schalter + "Als Kopie uebernehmen"
    if (this.ro || remote || !canEdit()) return;
    HK.nc && HK.nc.info().then(function (s) {
      if (s.me !== d.author) { card.appendChild(el('p', 'nc-by', T('Eingefügt aus dem Nextcloud einer anderen Person – nur sie kann die Freigaben ändern.'))); return; }
      var opts = el('div', 'nc-opts'); card.appendChild(opts);
      function sw(label, key, hint) {
        var l = el('label', 'nc-sw'), i = el('input'); i.type = 'checkbox'; i.checked = d[key] === true;
        l.appendChild(i); l.appendChild(el('span', null, label)); l.title = hint;
        i.addEventListener('change', function () { d[key] = i.checked; delete d.sig; self.changed(); });
        opts.appendChild(l);
      }
      sw(T('Auf veröffentlichter Seite zeigen'), 'public', T('Besucher der veröffentlichten Seite sehen Vorschau und Download (über Saga, nicht über deine Nextcloud-Adresse).'));
      sw(T('Über verbundene Server zeigen'), 'fed', T('Personen anderer Saga-Server, mit denen die Seite geteilt ist, sehen Vorschau und Download.'));
      if (d.kind !== 'folder') {
        var cp = el('button', 'btn nc-copy', T('Als Kopie übernehmen')); cp.type = 'button'; opts.appendChild(cp);
        cp.addEventListener('click', function () {
          cp.disabled = true;
          api('POST', '/api/nextcloud/import', foreign() ? { fileid: d.fileid, note: S.cur.id } : { fileid: d.fileid }).then(function (r) {
            var i = self.index(); if (i < 0) return;
            if (/^image\//.test(r.file.mime || '')) self.api.blocks.insert('image', { file: { url: r.file.url }, caption: '', withBorder: false, withBackground: false, stretched: false }, {}, i, true);
            else self.api.blocks.insert('attaches', { file: { url: r.file.url, name: r.file.name, size: r.file.size, extension: r.file.extension }, title: r.file.name }, {}, i, true);
            self.api.blocks.delete(i + 1);
          }).catch(function (e) { cp.disabled = false; HK.toast(e.message); });
        });
      }
    }).catch(function () {});
  };
  NextcloudTool.prototype.save = function () { return JSON.parse(JSON.stringify(this.data)); };
  NextcloudTool.prototype.validate = function (d) {
    if (!d || !d.fileid) return false;
    // fremder Block, der nicht schon in dieser Seite stand (Kopieren aus einer anderen Seite): nicht mitspeichern
    if (d.author && S.ncMe && d.author !== S.ncMe && !(S.ncKeys || {})[ncKey(d)]) {
      if (!this.warned) { this.warned = true; HK.toast(T('Nextcloud-Dateien anderer Personen lassen sich nicht in andere Seiten kopieren.')); }
      return false;
    }
    return true;
  };

  // "/Einbetten": YouTube als Player (youtube-nocookie), alle anderen Links als Karte (GoodNotes, Webseiten ...)
  function ytId(u) {
    var m = String(u || '').match(/(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/);
    return m ? m[1] : null;
  }
  function decodeAmp(s) { return String(s || '').replace(/&amp;/g, '&'); }          // der Server speichert & als &amp;
  function EmbedTool(o) {
    var d = o.data || {}; this.api = o.api; this.block = o.block; this.ro = !!o.readOnly; this.title = decodeAmp(d.title);
    this.url = /^https?:\/\/\S+$/i.test(decodeAmp(d.url)) ? decodeAmp(d.url) : '';      // nur http(s) - nie javascript: o. ae.
    // 2.5 (G2): Breite/Ausrichtung des Players; Felder anderer Clients bleiben beim Speichern erhalten
    this.hkW = sizeW(d.width); this.hkA = ALIGNS[d.align] ? d.align : null; this.hkRo = this.ro; this.hkExtra = {};
    var self = this; Object.keys(d).forEach(function (k) { if (['url', 'title', 'kind', 'width', 'align'].indexOf(k) < 0) self.hkExtra[k] = d[k]; });
  }
  EmbedTool.toolbox = { title: T('Einbetten (YouTube, Link)'), icon: '<svg width="17" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M10 9l5 3-5 3z"/></svg>' };
  EmbedTool.isReadOnlySupported = true;
  EmbedTool.pasteConfig = { patterns: { url: /^https?:\/\/[^\s]+$/i } };
  EmbedTool.prototype.render = function () { this.w = el('div', 'hk-embed'); this.draw(); return this.w; };
  EmbedTool.prototype.changed = function () { if (this.block && this.block.dispatchChange) this.block.dispatchChange(); };
  EmbedTool.prototype.draw = function () {
    var self = this, w = this.w; w.textContent = '';
    if (!this.url) {
      if (this.ro) return;
      var inp = el('input', 'hk-in hk-embed-in'); inp.type = 'url'; inp.placeholder = T('Link einfügen – YouTube, Webseite, GoodNotes … (Enter)');
      inp.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter') return; e.preventDefault(); e.stopPropagation();
        var v = inp.value.trim(); if (!/^https?:\/\/\S+$/i.test(v)) { HK.toast(T('Bitte einen Link mit http:// oder https://')); return; }
        self.url = v; self.draw(); self.changed();
      });
      w.appendChild(inp); setTimeout(function () { inp.focus(); }, 0); return;
    }
    var id = ytId(this.url);
    if (id) {
      var box = el('div', 'hk-embed-yt'), f = el('iframe');
      f.src = 'https://www.youtube-nocookie.com/embed/' + id; f.title = T('YouTube-Video'); f.loading = 'lazy';
      f.setAttribute('allow', 'accelerometer; encrypted-media; gyroscope; picture-in-picture; fullscreen');
      f.setAttribute('allowfullscreen', ''); f.setAttribute('referrerpolicy', 'strict-origin-when-cross-origin');
      box.appendChild(f); w.appendChild(box);
      this.hkBox = w; sizable(this, w, function () { return box; });
    } else {
      w.classList.remove('hk-sz', 'hk-iw', 'hk-al-left', 'hk-al-center', 'hk-al-right'); w.style.removeProperty('--iw');
      var u; try { u = new URL(this.url); } catch (e) { u = null; }
      var a = el('a', 'hk-embed-card'); a.href = this.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.appendChild(el('span', 'hk-embed-ic', /goodnotes/.test(this.url) ? '📒' : '🔗'));
      var tx = el('span', 'hk-embed-tx');
      tx.appendChild(el('span', 'hk-embed-t', this.title || (u ? u.hostname.replace(/^www\./, '') + (u.pathname.length > 1 ? u.pathname : '') : this.url)));
      tx.appendChild(el('span', 'hk-embed-u', u ? u.hostname.replace(/^www\./, '') : this.url));
      a.appendChild(tx); a.appendChild(el('span', 'hk-embed-go', '↗')); w.appendChild(a);
    }
    if (!this.ro) {
      var bar = el('div', 'hk-embed-bar');
      if (!id) {
        var tb = el('button', 'linkbtn', T('Titel')); tb.type = 'button';
        tb.addEventListener('click', function () { var t = prompt(T('Titel der Karte'), self.title || ''); if (t === null) return; self.title = t.trim().slice(0, 200); self.draw(); self.changed(); });
        bar.appendChild(tb);
      }
      var cb = el('button', 'linkbtn', T('Link ändern')); cb.type = 'button';
      cb.addEventListener('click', function () { self.url = ''; self.title = ''; self.draw(); self.changed(); });
      bar.appendChild(cb); w.appendChild(bar);
    }
  };
  EmbedTool.prototype.onPaste = function (e) {
    this.url = e.detail.data; if (this.w) this.draw(); this.changed();
    // Link aus der eigenen (verknuepften) Nextcloud -> Block "Nextcloud-Datei"
    var self = this, url = this.url;
    if (!HK.nc || !S.cur || remoteId(S.cur.id)) return;
    HK.nc.info().then(function (s) {
      if (!s.connected || !s.server || url.toLowerCase().indexOf(String(s.server).toLowerCase() + '/') !== 0) return null;
      return api('POST', '/api/nextcloud/resolve', { url: url }).then(function (r) {
        if (!r.match || self.url !== url) return;
        var i = -1;
        for (var k = 0, n = self.api.blocks.getBlocksCount(); k < n; k++) { var b = self.api.blocks.getBlockByIndex(k); if (b && b.holder && b.holder.contains(self.w)) { i = k; break; } }
        if (i < 0) return;
        var d = r.block; d.author = s.me; d.public = false; d.fed = false;
        S.ncKeys = S.ncKeys || {}; S.ncKeys[ncKey(d)] = true; S.ncStat = null;
        self.api.blocks.insert('nextcloud', d, {}, i, true); self.api.blocks.delete(i + 1);
        HK.toast(T('Nextcloud-Datei eingefügt. Alle, die diese Seite sehen, sehen auch diese Datei.'));
      });
    }).catch(function () { /* bleibt ein normaler Link */ });
  };
  EmbedTool.prototype.save = function () {
    var d = Object.assign({}, this.hkExtra, { url: this.url }); if (this.title) d.title = this.title;
    if (ytId(this.url)) { d.kind = 'youtube'; if (this.hkW) d.width = this.hkW; if (this.hkA) d.align = this.hkA; }   // Link-Karten: ohne Breite
    return d;
  };
  EmbedTool.prototype.renderSettings = function () { return this.url && ytId(this.url) ? alignItems(this) : []; };
  EmbedTool.prototype.validate = function (d) { return /^https?:\/\//i.test(d.url || ''); };

  var fTaskDue = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'short', day: 'numeric', month: 'short' });
  function TasksTool() {}
  TasksTool.toolbox = { title: T('Aufgaben'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6l2 2 4-4M4 14l2 2 4-4M13 7h7M13 15h7"/></svg>' };
  TasksTool.prototype.render = function () { this.w = el('div', 'embed-tasks'); isolate(this.w); this.draw(); return this.w; };
  TasksTool.prototype.draw = function () {
    var self = this, w = this.w, TS = HK.tasks;
    if (foreign()) { ownerOnly(w, '✓ ' + T('Aufgaben')); return; }
    // 2.5 (Paket 7): Inbox + offene Zeilen der Aufgabenquellen, fertig sortiert vom Server
    TS.load().then(function (d) {
      w.textContent = '';
      var open = d.items || d.open || [];
      var h = el('div', 'embed-head'); h.appendChild(el('span', 'embed-title-s', '✓ ' + T('Aufgaben'))); h.appendChild(el('span', 'db-count', T('{n} offen', { n: open.length })));
      var mg = el('button', 'etk-src-btn', '⚙'); mg.type = 'button'; mg.title = T('Aufgabenquellen verwalten'); mg.setAttribute('aria-label', T('Aufgabenquellen verwalten'));
      mg.addEventListener('click', function () { tasksSourcesUI(d, function () { self.draw(); }); });
      h.appendChild(mg);
      w.appendChild(h);
      var ul = el('div', 'etk-list');
      open.forEach(function (t) {
        var row = el('div', 'etk-row p' + (t.prio || 2) + (t.kind === 'row' ? ' is-src' : ''));
        var ck = el('button', 'etk-check'); ck.type = 'button'; ck.setAttribute('aria-label', T('Erledigt: {text}', { text: t.text }));
        if (t.kind === 'row' && !t.edit) { ck.disabled = true; ck.title = T('Nur lesen – du kannst diesen Eintrag nicht ändern.'); }
        ck.addEventListener('click', function () {
          row.classList.add('done');
          TS.done(t, true).then(function (r) {
            var msg = r && r.next_due ? T('Erledigt. Nächstes Mal: {date}', { date: fTaskDue.format(new Date(r.next_due + 'T00:00:00')) }) : T('Aufgabe erledigt');
            HK.toast(msg, T('Rückgängig'), function () {      // wie Dashboard und Apps: 8 s zum Zuruecknehmen
              TS.done(t, false, r ? r.prev : undefined).then(function () { self.draw(); wgSoon(); if (t.kind === 'row') refreshDbViews(t.src); })
                .catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
            }, 8000);
            self.draw(); wgSoon();                              // fix27 #3: Kennzahlen aus den Aufgaben sofort neu
            if (t.kind === 'row') refreshDbViews(t.src);
          }).catch(function (err) { row.classList.remove('done'); HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
        });
        row.appendChild(ck);
        var tx = el('span', 'etk-text', t.text);
        if (t.kind === 'row') {
          tx.classList.add('etk-open'); tx.title = T('Eintrag öffnen');
          tx.addEventListener('click', function () { openTaskRow(t, function () { self.draw(); wgSoon(); }); });
        }
        row.appendChild(tx);
        if (t.kind === 'row') {
          var bd = TS.badge(t, d);
          bd.addEventListener('click', function (e) { e.preventDefault(); openTaskRow(t, function () { self.draw(); wgSoon(); }); });
          row.appendChild(bd);
        }
        if (t.repeat) row.appendChild(el('span', 'etk-meta', '↻'));
        if (t.due) { var dm = el('span', 'etk-meta' + (t.overdue ? ' overdue' : ''), fTaskDue.format(new Date(t.due + 'T00:00:00')) + (t.time ? ' ' + t.time : ''));
          if (t.overdue) dm.insertBefore(el('span', 'sr-only', T('Überfällig') + ': '), dm.firstChild);   // A11Y-03: nicht nur ueber die Farbe
          row.appendChild(dm); }
        ul.appendChild(row);
      });
      if (!open.length) ul.appendChild(el('div', 'nt-empty', T('Alles erledigt 🎉')));
      w.appendChild(ul);
      var bar = el('div', 'etk-addbar');
      var add = el('input', 'etk-add'); add.type = 'text'; add.maxLength = 300; add.placeholder = T('+ Neue Aufgabe (Enter)'); add.setAttribute('aria-label', T('Neue Aufgabe'));
      var tg = TS.targetSelect(d, 'block');
      add.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' || !add.value.trim()) return;
        var text = add.value.trim(); add.value = '';
        TS.add(text, tg.hidden ? '' : tg.value).then(function () { self.draw(); wgSoon(); if (tg.value) refreshDbViews(+tg.value); })
          .catch(function (err) { HK.toast(T('Aufgabe nicht angelegt: {err}', { err: err.message })); });
      });
      bar.appendChild(add); bar.appendChild(tg);
      w.appendChild(bar);
    }).catch(function (err) { w.textContent = T('Aufgaben nicht geladen: {err}', { err: err.message }); });
  };
  // Zeile einer Aufgabenquelle als Seitenansicht oeffnen (Peek), danach Liste neu
  function openTaskRow(t, after) {
    return openPeek(t.id, { mode: 'side', dbId: t.src, ids: [t.id], refresh: function () { refreshDbViews(t.src); if (after) after(); } });
  }
  // Aufgabenquellen verwalten: Umfang je Quelle (alle / mir zugewiesen), entfernen; neue ueber das Menue der Datenbank
  function tasksSourcesUI(d, after) {
    openModal(T('Aufgabenquellen'), function (body) {
      var list = el('div', 'tsrc-list'); body.appendChild(list);
      function draw(srcs) {
        list.textContent = '';
        if (!srcs.length) list.appendChild(el('p', 'menu-hint', T('Noch keine Aufgabenquellen. Öffne eine Datenbank und wähle im Menü „Ansicht“ → „Als Aufgabenquelle verwenden …“.')));
        srcs.forEach(function (x) {
          var r = el('div', 'tsrc-row');
          var a = el('a', 'tsrc-name', (x.icon && !/^\//.test(x.icon) ? x.icon : '🗃️') + ' ' + (x.title || T('Unbenannt'))); a.href = '/notes#' + x.db;
          r.appendChild(a);
          if (!x.map) r.appendChild(el('span', 'tsrc-warn', x.unmapped ? T('keine Zuordnung mehr') : T('nicht erreichbar')));
          else {
            var sel = el('select', 'flt-val'); sel.setAttribute('aria-label', T('Welche Einträge'));
            [['all', T('alle offenen Einträge')], ['assigned', T('nur mir zugewiesene')]].forEach(function (o) {
              var e = el('option', null, o[1]); e.value = o[0]; if (o[0] === 'assigned' && !x.map.assignee) e.disabled = true; sel.appendChild(e);
            });
            sel.value = x.scope;
            sel.addEventListener('change', function () {
              api('PUT', '/api/notes/' + x.db + '/tasksource', { scope: sel.value }).then(reload).catch(function (err) { HK.toast(err.message); reload(); });
            });
            r.appendChild(sel);
            r.appendChild(el('span', 'tsrc-n', T('{n} offen', { n: x.count })));
          }
          var del = el('button', 'flt-x', '×'); del.type = 'button'; del.setAttribute('aria-label', T('Aufgabenquelle entfernen'));
          del.addEventListener('click', function () { api('DELETE', '/api/notes/' + x.db + '/tasksource').then(reload, reload); });
          r.appendChild(del);
          list.appendChild(r);
        });
      }
      function reload() { return api('GET', '/api/tasks/sources').then(function (r) { draw(r.sources || []); if (after) after(); }); }
      draw(d.sources || []);
      body.appendChild(el('p', 'menu-hint', T('Eigene Datenbanken zeigen alle offenen Einträge, geteilte nur die dir zugewiesenen – je Quelle umschaltbar. Höchstens 20 Quellen.')));
    });
  }
  // Datenbank als Aufgabenquelle einrichten (Menue "Ansicht"): Zuordnung (aus den Typen vorgeschlagen) und Umfang
  function taskSourceDialog(dbId, schema, after) {
    api('GET', '/api/notes/' + dbId + '/tasksource').then(function (info) {
      openModal(T('Als Aufgabenquelle verwenden'), function (body) {
        var mp = Object.assign({}, info.map || info.suggest || {}), props = (schema && schema.props) || [];
        var box = el('div', 'flt-box tsrc-dlg'); body.appendChild(box);
        function field(lbl, node) { var l = el('label', 'cfg-line'); l.appendChild(el('span', 'cfg-lbl', lbl)); l.appendChild(node); box.appendChild(l); return node; }
        function pick(lbl, key, types, none) {
          var s = el('select', 'flt-val'), list = props.filter(function (p) { return types.indexOf(p.type) >= 0; });
          if (none) { var o0 = el('option', null, T('– keine –')); o0.value = ''; s.appendChild(o0); }
          list.forEach(function (p) { var o = el('option', null, p.name + (p.status ? ' (' + T('Status') + ')' : '')); o.value = p.id; s.appendChild(o); });
          s.value = mp[key] || ''; s.disabled = !info.can_map;
          s.addEventListener('change', function () { if (s.value) mp[key] = s.value; else delete mp[key]; if (key === 'done') { delete mp.done_values; delete mp.open_value; } draw(); });
          field(lbl, s);
          return list.length;
        }
        function draw() {
          box.textContent = '';
          if (!pick(T('Erledigt, wenn'), 'done', ['select', 'checkbox'])) { box.appendChild(el('p', 'menu-hint', T('Dafür braucht die Datenbank eine Status-, Häkchen- oder Auswahl-Eigenschaft.'))); return; }
          var dp = props.find(function (p) { return p.id === mp.done; });
          if (!dp && props.length) { mp.done = (props.find(function (p) { return p.type === 'select' || p.type === 'checkbox'; }) || {}).id; dp = props.find(function (p) { return p.id === mp.done; }); }
          if (dp && dp.type === 'select' && !dp.status) {
            var vals = el('div', 'tsrc-vals'); box.appendChild(el('div', 'cfg-lbl', T('Diese Werte gelten als erledigt:')));
            (dp.options || []).forEach(function (o) {
              var l = el('label', 'vs-row vs-check'), cb = el('input'); cb.type = 'checkbox'; cb.checked = (mp.done_values || []).indexOf(o.id) >= 0; cb.disabled = !info.can_map;
              cb.addEventListener('change', function () { var v = (mp.done_values || []).filter(function (x) { return x !== o.id; }); if (cb.checked) v.push(o.id); mp.done_values = v; });
              l.appendChild(cb); l.appendChild(el('span', 'vs-lbl', o.name)); vals.appendChild(l);
            });
            box.appendChild(vals);
          } else if (dp && dp.status) box.appendChild(el('p', 'menu-hint', T('Erledigt = Optionen der Gruppe „Erledigt“.')));
          pick(T('Fällig'), 'due', ['date'], true);
          pick(T('Priorität'), 'prio', ['select'], true);
          pick(T('Zugewiesen (Person)'), 'assignee', ['person'], true);
          if (!info.can_map) box.appendChild(el('p', 'menu-hint', T('Die Zuordnung ändern können nur Personen mit „Bearbeiten“.')));
        }
        draw();
        var scope = el('select', 'flt-val');
        [['all', T('alle offenen Einträge')], ['assigned', T('nur mir zugewiesene')]].forEach(function (o) { var e = el('option', null, o[1]); e.value = o[0]; scope.appendChild(e); });
        scope.value = info.scope || info.default_scope || 'all';
        var sl = el('label', 'cfg-line'); sl.appendChild(el('span', 'cfg-lbl', T('In meiner Aufgabenliste'))); sl.appendChild(scope); body.appendChild(sl);
        body.appendChild(el('p', 'menu-hint', T('Abhaken in der Aufgabenliste setzt den Wert „erledigt“ in dieser Datenbank – für alle, die sie sehen.')));
        var bar = el('div', 'dlg-actions');
        if (info.map && info.can_map) {
          var off = el('button', 'btn btn-danger', T('Keine Aufgabenquelle mehr')); off.type = 'button';
          off.addEventListener('click', function () { api('PUT', '/api/notes/' + dbId + '/tasksource', { map: null }).then(function () { closeModal(); HK.toast(T('Aufgabenquelle entfernt')); if (after) after(); }).catch(function (err) { HK.toast(err.message); }); });
          bar.appendChild(off);
        }
        if (info.scope) {
          var un = el('button', 'btn', T('Nicht in meiner Liste')); un.type = 'button';
          un.addEventListener('click', function () { api('DELETE', '/api/notes/' + dbId + '/tasksource').then(function () { closeModal(); if (after) after(); }); });
          bar.appendChild(un);
        }
        var okb = el('button', 'btn btn-primary', T('Speichern')); okb.type = 'button';
        okb.addEventListener('click', function () {
          var b = { scope: scope.value };
          if (info.can_map) b.map = mp;
          api('PUT', '/api/notes/' + dbId + '/tasksource', b).then(function () { closeModal(); HK.toast(T('Erscheint jetzt in deiner Aufgabenliste ✓')); if (after) after(); })
            .catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
        });
        bar.appendChild(okb); body.appendChild(bar);
      });
    }).catch(function (err) { HK.toast(err.message); });
  }
  TasksTool.prototype.save = function () { return {}; };

  // --- Seitenleiste ein/aus (pro Browser) und volle Breite (pro Seite, Server) ------
  var isMacKey = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  function setSide(show) {
    peek(false, true);
    document.body.classList.toggle('side-hidden', !show);
    var b = $('pg-side-btn'); b.setAttribute('aria-pressed', show ? 'true' : 'false');
    b.title = (show ? T('Seitenleiste ausblenden') : T('Seitenleiste einblenden')) + (isMacKey ? ' (⌘\\)' : ' (' + T('Strg') + '+\\)');
    HK.store('hk-pg-side', show ? '1' : '0');
  }
  // Schmale Fenster (Handy): Seitenleiste als Schublade von links ueber dem Inhalt; der Inhalt steht sofort oben.
  // Die Einstellung "ausgeblendet" (breite Fenster) bleibt davon unberuehrt.
  var narrow = window.matchMedia('(max-width: 760px)'), scrim = null;
  function drawerMode() { return !!narrow && narrow.matches && document.body.classList.contains('notes-page') && !document.body.classList.contains('embed'); }
  function drawer(open) {
    if (!drawerMode() && open) return;
    document.body.classList.toggle('side-open', !!open);
    if (!scrim) {
      scrim = el('div', 'pg-scrim'); scrim.hidden = true; document.body.appendChild(scrim);
      scrim.addEventListener('click', function () { drawer(false); });
    }
    scrim.hidden = !open;
    // A11Y-37: offene Schublade ist modal - der verdeckte Inhalt (und Kopf ausser dem Schalter) ist so lange nicht bedienbar
    [].forEach.call(document.querySelectorAll('#pages > :not(#pg-side), .np-head > :not(#pg-side-btn), #mob-tabs'), function (x) { x.inert = !!open; });
    var b = $('pg-side-btn');
    if (b && drawerMode()) { b.setAttribute('aria-expanded', open ? 'true' : 'false'); b.title = open ? T('Seitenleiste schließen') : T('Seiten anzeigen'); }
    // Suchfeld nur mit Maus/Tastatur fokussieren - auf Touch-Geraeten sprang sonst bei jedem Oeffnen die Tastatur auf
    if (open && finePointer.matches) { var f = $('pg-search'); if (f) setTimeout(function () { f.focus({ preventScroll: true }); }, 60); }
  }
  var finePointer = window.matchMedia('(hover: hover) and (pointer: fine)');
  // Zugeklappt (breite Fenster, Maus): Knopf oder linken Rand ueberfahren -> Seitenleiste schwebt als Karte herein
  // (wie Notion); verschwindet kurz nachdem die Maus Karte, Knopf und Rand verlassen hat.
  // Offen bleibt sie, solange die Maus waagrecht im Bereich der Leiste steht - auch ueber Elementen, die im DOM in der Kopfzeile
  // liegen und nur optisch in der Leiste sitzen ("Saga", Glocke, Knopf, Kontoknopf), und solange ein Menue aus ihr offen ist.
  var peekTimer = 0, peekZone = null, peekX = -1;
  function peekable() { return finePointer.matches && !drawerMode() && document.body.classList.contains('side-hidden'); }
  function peekInside() { var s = $('pg-side'); return !!s && peekX >= 0 && peekX <= s.getBoundingClientRect().right + 6; }
  function peek(on, now) {
    clearTimeout(peekTimer); peekTimer = 0;
    if (!on) {
      if (now) { document.body.classList.remove('side-peek'); return; }
      var drop = function () {
        peekTimer = 0;
        if (HK.menuFrom && (HK.menuFrom($('pg-side')) || HK.menuFrom($('hk-user')))) { peekTimer = setTimeout(drop, 300); return; }
        if (peekInside()) return;
        document.body.classList.remove('side-peek');
      };
      peekTimer = setTimeout(drop, 280);
      return;
    }
    if (!peekable()) return;
    document.body.classList.add('side-peek');
  }
  function peekWire() {
    if (peekZone || !document.body.classList.contains('notes-page') || document.body.classList.contains('embed')) return;
    peekZone = el('div', 'pg-peek-zone'); peekZone.setAttribute('aria-hidden', 'true'); document.body.appendChild(peekZone);
    [peekZone, $('pg-side-btn')].forEach(function (x) {
      if (x) x.addEventListener('mouseenter', function () { if (peekable()) peek(true); });
    });
    document.addEventListener('pointermove', function (e) {
      if (e.pointerType && e.pointerType !== 'mouse') return;
      peekX = e.clientX;
      if (!document.body.classList.contains('side-peek')) return;
      if (peekInside()) { clearTimeout(peekTimer); peekTimer = 0; } else if (!peekTimer) peek(false);
    }, { passive: true });
    // Fokus per Tastatur in der schwebenden Leiste: offen lassen, beim Verlassen schliessen
    $('pg-side').addEventListener('focusin', function () { if (document.body.classList.contains('side-peek')) clearTimeout(peekTimer); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && document.body.classList.contains('side-peek')) peek(false, true); });
  }
  narrow.addEventListener('change', function () { drawer(false); });
  if (document.body.classList.contains('notes-page') && !document.body.classList.contains('embed')) {
    setSide(HK.store('hk-pg-side') !== '0');
    if (drawerMode()) drawer(false);
    peekWire();
    $('pg-side-btn').addEventListener('click', function () {
      if (drawerMode()) drawer(!document.body.classList.contains('side-open'));
      else setSide(document.body.classList.contains('side-hidden'));
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && document.body.classList.contains('side-open')) { drawer(false); $('pg-side-btn').focus(); return; }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === '\\' || e.code === 'Backslash')) {
        e.preventDefault();
        if (drawerMode()) drawer(!document.body.classList.contains('side-open')); else setSide(document.body.classList.contains('side-hidden'));
      }
    });
    // Papierkorb/Archiv aus der Schublade: danach Inhalt zeigen
    ['pg-trash-btn', 'pg-archive-btn', 'pg-qs-btn'].forEach(function (id) { var x = $(id); if (x) x.addEventListener('click', function () { drawer(false); }); });
  }
  // 2.5 (G9): Schrift (Standard, Serif, Mono) und kleiner Text je Seite - wie "Volle Breite" auf dem Server gespeichert
  function applyFont(n) {
    var pg = $('page'); if (!pg) return;
    pg.classList.toggle('pf-serif', !!n && n.font === 'serif'); pg.classList.toggle('pf-mono', !!n && n.font === 'mono');
    pg.classList.toggle('p-small', !!n && !!n.small);
  }
  function fontKnown(c) { return !!c && Object.prototype.hasOwnProperty.call(c, 'font'); }     // aeltere Server liefern font nicht
  function setDesign(b) {
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, b).then(function () {
      if (!S.cur || S.cur.id !== id) return;
      if ('font' in b) S.cur.font = b.font === 'default' ? null : b.font;
      if ('small' in b) S.cur.small = !!b.small;
      applyFont(S.cur);
    }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  }
  function setWide(on) {
    var id = S.cur.id;
    api('PATCH', '/api/notes/' + id, { wide: on }).then(function () {
      if (S.cur && S.cur.id === id) { S.cur.wide = on; $('page').classList.toggle('wide', on); }
    }).catch(function (err) { HK.toast(T('Nicht gespeichert: {err}', { err: err.message })); });
  }

  // --- Spalten: jede Spalte ist ein eigener Editor (Editor-in-Editor) ----------------
  function nestedTools() { var t = {}, src = S.tools || ttTools(); Object.keys(src).forEach(function (k) { if (k !== 'columns') t[k] = src[k]; }); return t; }
  // Tiptap (kein S.tools): Blocktypen des Saga-Schemas als Werkzeugliste fuer cleanClip
  function ttTools() {
    var t = {}; ((window.HKPmSchema && HKPmSchema.BLOCKS) || []).forEach(function (k) { if (k !== 'synced_ref' && k !== 'unknown') t[k] = 1; });
    return t;
  }
  // 2.5 (P6-6): im synchronisierten Block keine weiteren synchronisierten Bloecke (der Server loest sie ohnehin auf)
  function syncedInner() { var t = nestedTools(); delete t.synced; delete t.hksync; return t; }
  // Editor.js kennt destroy() erst, wenn der Editor fertig ist - sonst danach abbauen (schneller Seitenwechsel)
  function killEditor(ed) {
    (S.eds || []).forEach(function (x) { if (x.ed === ed) x.dead = true; });
    S.eds = (S.eds || []).filter(function (x) { return !x.dead; });
    var k = function () { try { if (typeof ed.destroy === 'function') ed.destroy(); } catch (x) { /* schon weg */ } };
    if (typeof ed.destroy === 'function') k(); else if (ed.isReady) ed.isReady.then(k, function () {});
  }
  function nestedEditor(holder, blocks, placeholder, noSynced) {
    var tools = noSynced ? syncedInner() : nestedTools();
    var ed = new window.EditorJS({
      holder: holder, data: { blocks: blocks || [] }, tools: tools, i18n: I18N, minHeight: 24, placeholder: placeholder,
      tunes: noSynced ? BLOCK_TUNES.filter(function (x) { return x !== 'hksync'; }) : BLOCK_TUNES,
      inlineToolbar: INLINE_TB,
      onChange: edChanged
    });
    holder.addEventListener('input', function () { if (!S.loading) tryShortcut(ed); });   // Markdown-Kuerzel im eigenen Editor
    // fuer Tastenkuerzel und die Editor-Fassade. Spalten bauen ihre Editoren, bevor der Block im DOM haengt: einen
    // Eintrag, der noch nie im DOM hing, nicht gleich verwerfen (sonst blieb beim Laden nur die letzte Spalte, T1) -
    // abgehaengte (Seitenwechsel, Block weg) und abgebaute (killEditor) schon
    var now = Date.now();
    S.eds = (S.eds || []).filter(function (x) {
      if (x.holder.isConnected) { x.seen = true; return true; }
      return !x.seen && !x.dead && now - x.at < 10000;
    });
    S.eds.push({ ed: ed, holder: holder, tools: tools, at: now });
    ed.isReady.then(function () { decorateLinks(); });                                       // Verweise als Marken
    return ed;
  }
  var COLS = new WeakMap();                      // Spalten-Element -> Werkzeug (fuer Zusammenfuehren)
  function ColumnsTool(o) {
    var d = o.data || {};
    this.cols = (d.cols && d.cols.length ? d.cols : [{ blocks: [] }, { blocks: [] }]).slice(0, 6);   // 2.5 (P6-0): bis 6 Spalten (wie der Server)
    this.editors = [];
    this.api = o.api; this.block = o.block;
    this.ws = colWeights(this.cols);                // 2.5 (G1): relative Breiten (null = alle gleich)
  }
  // Gewichte nur, wenn jede Spalte eines hat (wie der Server), sonst null; Summe 1
  function colWeights(cols) {
    if (!cols || cols.length < 2) return null;
    var ok = cols.every(function (c) { return c && typeof c.w === 'number' && isFinite(c.w) && c.w > 0; });
    if (!ok) return null;
    var tot = cols.reduce(function (a, c) { return a + c.w; }, 0);
    return cols.map(function (c) { return c.w / tot; });
  }
  ColumnsTool.toolbox = { title: T('Spalten'),
    icon: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16"/></svg>' };
  ColumnsTool.prototype.render = function () {
    var self = this, w = el('div', 'cols'); this.w = w; COLS.set(w, this);
    w.style.setProperty('--cols', String(this.cols.length));
    isolate(w);                    // Tastatur der Spalten-Editoren nicht an den aeusseren Editor weiterreichen
    this.cols.forEach(function (c, i) { self.editors[i] = self.column(c, i); });
    this.ctl(); this.grid();
    return w;
  };
  // Breiten als grid-template-columns (fr) und Ziehgriffe zwischen den Spalten (2.5, G1)
  ColumnsTool.prototype.grid = function () {
    var self = this, w = this.w, n = this.editors.length;
    w.classList.toggle('cols-many', n >= 5);        // 2.5 (P6-1): 5-6 Spalten - unter 1100 px in Dreierreihen (CSS)
    [2, 3, 4, 5, 6].forEach(function (k) { w.classList.toggle('cols-n' + k, n === k); });   // Umbruch nach Containerbreite (CSS)
    if (this.ws && this.ws.length !== n) this.ws = null;
    if (this.ws) w.style.setProperty('--cols-t', frs(this.ws)); else w.style.removeProperty('--cols-t');
    w.classList.toggle('cols-w', !!this.ws);
    [].forEach.call(w.querySelectorAll(':scope > .col-rs'), function (x) { x.remove(); });
    if (roRole()) return;
    for (var i = 0; i < n - 1; i++) (function (i) {
      var h = el('div', 'col-rs'); h.contentEditable = 'false'; h.dataset.mutationFree = 'true'; h.setAttribute('aria-hidden', 'true');
      h.title = T('Ziehen ändert die Spaltenbreite, Doppelklick setzt beide gleich');
      w.appendChild(h); self.placeRs(h, i);
      h.addEventListener('mousedown', function (e) { e.stopPropagation(); });
      h.addEventListener('dblclick', function (e) {
        e.preventDefault(); e.stopPropagation(); if (readOnly()) return;
        var ws = self.ws ? self.ws.slice() : self.equal(), sum = ws[i] + ws[i + 1];
        ws[i] = ws[i + 1] = sum / 2; self.setWs(ws, true);
      });
      h.addEventListener('pointerdown', function (e) {
        if (readOnly() || e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        var box = w.getBoundingClientRect(), start = self.ws ? self.ws.slice() : self.equal(), before = JSON.stringify(self.ws);
        var left = start.slice(0, i).reduce(function (a, x) { return a + x; }, 0), pair = start[i] + start[i + 1];
        var gap = parseFloat(getComputedStyle(w).columnGap) || 0, usable = box.width - gap * (n - 1);
        if (usable <= 0) return;
        try { h.setPointerCapture(e.pointerId); } catch (x) { /* egal */ }
        document.body.classList.add('hk-resizing'); h.classList.add('on');
        function mv(ev) {
          var x = (ev.clientX - box.left - gap * (i + 0.5)) / usable - left, a = Math.round((left + x) * 20) / 20 - left;   // Einrasten: 5-%-Schritte
          a = Math.min(pair - 0.15, Math.max(0.15, a));
          var ws = start.slice(); ws[i] = a; ws[i + 1] = pair - a; self.setWs(ws, false);
        }
        function up() {
          h.removeEventListener('pointermove', mv); h.removeEventListener('pointerup', up); h.removeEventListener('pointercancel', up);
          document.body.classList.remove('hk-resizing'); h.classList.remove('on');
          if (JSON.stringify(self.ws) !== before) self.changed();
        }
        h.addEventListener('pointermove', mv); h.addEventListener('pointerup', up); h.addEventListener('pointercancel', up);
      });
    })(i);
  };
  function frs(ws) { return ws.map(function (x) { return 'minmax(0,' + (Math.round(x * 1000) / 1000) + 'fr)'; }).join(' '); }
  ColumnsTool.prototype.equal = function () { var n = this.editors.length, a = []; for (var i = 0; i < n; i++) a.push(1 / n); return a; };
  ColumnsTool.prototype.placeRs = function (h, i) {
    var ws = this.ws || this.equal(), x = ws.slice(0, i + 1).reduce(function (a, v) { return a + v; }, 0);
    h.style.setProperty('--rs-f', String(Math.round(x * 10000) / 10000)); h.style.setProperty('--rs-i', String(i));   // CSS: Abstand mitrechnen
  };
  ColumnsTool.prototype.setWs = function (ws, save) {
    var eq = ws.every(function (x) { return Math.abs(x - 1 / ws.length) < 0.004; });
    this.ws = eq ? null : ws.map(function (x) { return Math.round(x * 100) / 100; });
    var self = this, w = this.w;
    if (this.ws) w.style.setProperty('--cols-t', frs(this.ws)); else w.style.removeProperty('--cols-t');
    w.classList.toggle('cols-w', !!this.ws);
    [].forEach.call(w.querySelectorAll(':scope > .col-rs'), function (h, i) { self.placeRs(h, i); });
    if (save) this.changed();
  };
  ColumnsTool.prototype.changed = function () {
    if (this.block && this.block.dispatchChange) this.block.dispatchChange();
    if (!S.loading) { S.dirtyBody = true; schedule(); }
  };
  // Sichtbare Leiste "Spalten: 2 3 4 5 6" oben rechts (das Block-Menue zeigt beim Ueberfahren die INNEREN Bloecke)
  ColumnsTool.prototype.ctl = function () {
    var self = this, bar = el('div', 'cols-ctl'); bar.contentEditable = 'false';
    bar.appendChild(el('span', 'cols-ctl-t', T('Spalten')));
    [2, 3, 4, 5, 6].forEach(function (n) {                 // 2.5 (P6-1, P6-E7): bis 6 Spalten
      var b = el('button', 'cols-ctl-b' + (self.editors.length === n ? ' on' : ''), String(n)); b.type = 'button';
      b.setAttribute('aria-label', T('{n} Spalten', { n: n })); b.setAttribute('aria-pressed', self.editors.length === n ? 'true' : 'false');
      b.addEventListener('click', function () { self.setCount(n); });
      bar.appendChild(b);
    });
    // Wie Notion: Bloecke unter den Spalten in eine Spalte holen; gestapelte Spalten-Bloecke zusammenfuehren
    var extra = el('span', 'cols-ctl-x'); bar.appendChild(extra);
    bar.addEventListener('mouseenter', function () { self.ctlExtra(extra); });
    bar.addEventListener('focusin', function () { self.ctlExtra(extra); });
    this.w.appendChild(bar);
  };
  ColumnsTool.prototype.index = function () {      // Position dieses Spalten-Blocks im aeusseren Editor
    for (var i = 0, n = this.api.blocks.getBlocksCount(); i < n; i++) {
      var b = this.api.blocks.getBlockByIndex(i); if (b && b.holder && b.holder.contains(this.w)) return i;
    }
    return -1;
  };
  ColumnsTool.prototype.ctlExtra = function (box) {
    var self = this, i = this.index(); box.textContent = '';
    var next = i >= 0 ? this.api.blocks.getBlockByIndex(i + 1) : null; if (!next) return;
    box.appendChild(el('span', 'cols-ctl-sep', '|'));
    if (next.name === 'columns') {
      var m = el('button', 'cols-ctl-b wide', '⤓ ' + T('Zusammenführen')); m.type = 'button';
      m.title = T('Spalten darunter mit diesen zusammenführen (Spalte 1 + 1, 2 + 2 …)');
      m.addEventListener('click', function () { self.mergeBelow(i, next); });
      box.appendChild(m);
    } else {
      box.appendChild(el('span', 'cols-ctl-t', T('↑ Block darunter →')));
      this.editors.forEach(function (_, ci) {
        var b = el('button', 'cols-ctl-b', String(ci + 1)); b.type = 'button'; b.title = T('Block unter den Spalten ans Ende von Spalte {n}', { n: ci + 1 });
        b.addEventListener('click', function () { self.takeBelow(i, next, ci); });
        box.appendChild(b);
      });
    }
  };
  ColumnsTool.prototype.rebuild = function (cols) {
    var self = this;
    this.editors.forEach(function (ed) { try { ed.destroy(); } catch (x) { /* schon weg */ } });
    this.editors = []; this.cols = cols; this.w.textContent = ''; this.w.style.setProperty('--cols', String(cols.length));
    cols.forEach(function (c, i) { self.editors[i] = self.column(c, i); });
    this.ws = null; this.ctl(); this.grid(); S.dirtyBody = true; schedule();
  };
  // Eine Spalte: eigener Editor + "+ Block" darunter (in GENAU dieser Spalte weiterschreiben, wie Notion)
  ColumnsTool.prototype.column = function (c, i) {
    var col = el('div', 'col'), h = el('div', 'col-ed'), add = el('button', 'col-add', T('+ Block'));
    add.type = 'button'; add.title = T('Neuer Block am Ende dieser Spalte');
    col.appendChild(h); col.appendChild(add); this.w.appendChild(col);
    col.addEventListener('pointerdown', function (e) {        // Fix27 #17: Touch - Leisten nur an der angetippten Spalte (CSS .col-tap)
      if (e.pointerType === 'mouse') return;
      [].forEach.call(document.querySelectorAll('.col-tap'), function (x) { if (x !== col && !x.contains(col)) x.classList.remove('col-tap'); });
      col.classList.add('col-tap'); if (col.parentNode) col.parentNode.classList.add('col-tap');
    });
    var ed = nestedEditor(h, c.blocks, T("Spalte – '/' für Blöcke"));
    add.addEventListener('click', function () {
      ed.isReady.then(function () {
        var n = ed.blocks.getBlocksCount(), last = n ? ed.blocks.getBlockByIndex(n - 1) : null;
        if (last && last.name === 'paragraph' && !last.holder.textContent.trim()) { ed.caret.setToBlock(n - 1, 'end'); return; }   // leerer Absatz da: dorthin
        ed.blocks.insert('paragraph', {}, {}, n, true);
        ed.caret.setToBlock(n, 'start');
      });
    });
    return ed;
  };
  ColumnsTool.prototype.mergeBelow = function (i, next) {
    var self = this, other = COLS.get(next.holder.querySelector('.cols'));
    if (!other) return;
    Promise.all([this.save(), other.save()]).then(function (r) {
      var a = r[0].cols, b = r[1].cols, n = Math.min(6, Math.max(a.length, b.length)), cols = [];
      for (var k = 0; k < n; k++) cols.push({ blocks: ((a[k] || {}).blocks || []).concat((b[k] || {}).blocks || []) });
      self.api.blocks.delete(i + 1);
      self.rebuild(cols);
      HK.toast(T('Spalten zusammengeführt'));
    });
  };
  ColumnsTool.prototype.takeBelow = function (i, next, ci) {
    var self = this;
    Promise.all([next.save(), this.save()]).then(function (r) {
      var saved = r[0]; if (!saved || !saved.tool) return;
      var cols = r[1].cols;
      cols[ci].blocks = (cols[ci].blocks || []).concat([{ type: saved.tool, data: saved.data }]);
      self.api.blocks.delete(i + 1);
      self.rebuild(cols);
    });
  };
  ColumnsTool.prototype.destroy = function () { this.editors.forEach(killEditor); this.editors = []; };
  ColumnsTool.prototype.setCount = function (n) {
    var self = this;
    if (n === this.editors.length) return;
    this.save().then(function (d) {
      var cols = d.cols;
      if (n < cols.length) {                      // Inhalt entfernter Spalten in die letzte verbleibende Spalte
        var keep = cols.slice(0, n);
        cols.slice(n).forEach(function (c) { keep[n - 1].blocks = keep[n - 1].blocks.concat(c.blocks); });
        cols = keep;
      }
      while (cols.length < n) cols.push({ blocks: [] });
      self.editors.forEach(function (ed) { try { ed.destroy(); } catch (x) { /* schon weg */ } });
      self.editors = []; self.cols = cols; self.w.textContent = ''; self.w.style.setProperty('--cols', String(n));
      cols.forEach(function (c, i) { self.editors[i] = self.column(c, i); });
      self.ws = null; self.ctl(); self.grid(); S.dirtyBody = true; schedule();     // andere Anzahl: wieder gleich breit
    });
  };
  ColumnsTool.prototype.save = function () {
    var self = this;
    return Promise.all(this.editors.map(function (e) { return e.isReady.then(function () { return e.save(); }); }))
      .then(function (outs) {
        var ws = self.ws && self.ws.length === outs.length ? self.ws : null;
        return { cols: outs.map(function (o, i) {
          var c = Object.assign({}, self.cols[i] && typeof self.cols[i] === 'object' ? self.cols[i] : {}, { blocks: o.blocks });   // fremde Felder bleiben
          if (ws) c.w = ws[i]; else delete c.w;
          return c;
        }) };
      });
  };

  // --- Seitenbaum: Seiten per Ziehen verschieben (wie in Notion) -----------------------
  // oberes Viertel = davor, unteres Viertel = danach, Mitte = als Unterseite hinein
  var dragPage = null;
  function dropZone(row, p, e) {
    if (!dragPage || dragPage === p.id || descendants(dragPage).indexOf(p.id) >= 0) return null;
    var r = row.getBoundingClientRect(), y = (e.clientY - r.top) / r.height;
    if (p.kind === 'database') return y < 0.5 ? 'before' : 'after';     // nicht in eine Datenbank hinein
    return y < 0.28 ? 'before' : y > 0.72 ? 'after' : 'inside';
  }
  function clearDrop() { [].forEach.call(document.querySelectorAll('.drop-before, .drop-after, .drop-inside, .drop-root'), function (x) { x.classList.remove('drop-before', 'drop-after', 'drop-inside', 'drop-root'); }); }
  // "Verschieben nach" im Seitenmenue: Baum und Pfad sofort umstellen (der Server antwortet erst nach ~1 s), danach
  // Rueckmeldung mit dem Ziel (BUG-096)
  function moveFromMenu(id, parentId) {
    var p = byId(id), idx = children(parentId).length, prev = p ? p.parent_id : null;
    if (S.cur && S.cur.id === id) S.cur.parent_id = parentId;
    if (p) { p.parent_id = parentId; dropIdx(); if (parentId) { S.open[parentId] = true; saveOpen(); } renderTree(); renderCrumbs(); }
    return api('POST', '/api/notes/' + id + '/move', { parent_id: parentId, index: idx })
      .then(function () {
        HK.toast(parentId ? T('Verschoben nach „{name}“', { name: label(byId(parentId) || {}) }) : T('Auf die oberste Ebene verschoben'));
        return loadList();
      })
      .catch(function (err) { if (p) { p.parent_id = prev; dropIdx(); renderTree(); renderCrumbs(); } HK.toast(T('Nicht verschoben: {err}', { err: err.message })); });
  }
  function movePageTo(id, parentId, index) {
    return api('POST', '/api/notes/' + id + '/move', { parent_id: parentId, index: index })
      .then(function () { if (parentId) { S.open[parentId] = true; saveOpen(); } return loadList(); })
      .catch(function (err) { HK.toast(T('Nicht verschoben: {err}', { err: err.message })); });
  }
  function treeDnd(row, p) {
    row.draggable = true;
    row.addEventListener('dragstart', function (e) {
      dragPage = p.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', label(p)); row.classList.add('dragging');
    });
    row.addEventListener('dragend', function () { dragPage = null; row.classList.remove('dragging'); clearDrop(); });
    row.addEventListener('dragover', function (e) {
      var z = dropZone(row, p, e); if (!z) return;
      e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'move';
      clearDrop(); row.classList.add('drop-' + z);
    });
    row.addEventListener('dragleave', function (e) { if (!row.contains(e.relatedTarget)) row.classList.remove('drop-before', 'drop-after', 'drop-inside'); });
    row.addEventListener('drop', function (e) {
      var z = dropZone(row, p, e), id = dragPage; clearDrop(); if (!z) return;
      e.preventDefault(); e.stopPropagation();
      if (z === 'inside') return movePageTo(id, p.id, children(p.id).length);
      var parentId = p.parent_id && byId(p.parent_id) ? p.parent_id : null;
      var sib = children(parentId).filter(function (x) { return x.id !== id; }).map(function (x) { return x.id; });
      movePageTo(id, parentId, sib.indexOf(p.id) + (z === 'after' ? 1 : 0));
    });
  }
  function treeRootDnd(ul) {           // auf freie Flaeche unter dem Baum ziehen = oberste Ebene, ans Ende
    if (ul.dataset.dnd) return; ul.dataset.dnd = '1';
    ul.addEventListener('dragover', function (e) { if (!dragPage || e.target !== ul) return; e.preventDefault(); clearDrop(); ul.classList.add('drop-root'); });
    ul.addEventListener('dragleave', function (e) { if (e.target === ul) ul.classList.remove('drop-root'); });
    ul.addEventListener('drop', function (e) {
      if (!dragPage || e.target !== ul) return; e.preventDefault(); var id = dragPage; clearDrop();
      movePageTo(id, null, children(null).length);
    });
  }

  // --- Seite duplizieren (Kopie direkt unter dem Original) -----------------------------
  function duplicatePage() {
    var src = S.cur, parentId = src.parent_id && byId(src.parent_id) ? src.parent_id : null;
    save().then(function () { return api('POST', '/api/notes/' + src.id + '/duplicate', { parent_id: parentId, title: T('{name} (Kopie)', { name: label(src) }) }); })
      .then(function (d) {
        var sib = children(parentId).map(function (x) { return x.id; });
        return api('POST', '/api/notes/' + d.id + '/move', { parent_id: parentId, index: sib.indexOf(src.id) + 1 })
          .then(function () { return loadList(); }).then(function () { return openPage(d.id); });
      })
      .then(function () { HK.toast(src.kind === 'database' ? T('Datenbank dupliziert (Spalten und Ansichten, ohne Einträge)') : T('Seite dupliziert')); })
      .catch(function (err) { HK.toast(T('Nicht dupliziert: {err}', { err: err.message })); });
  }

  // --- Peek: die ECHTE Seite als eingebetteter Rahmen (/notes?embed=1#id) - zeigt alles, was eine Seite kann
  var EMBED = document.body.classList.contains('embed');
  var PK = { id: null, ctx: null };
  function peekModeUI() {
    var c = PK.ctx.mode === 'center';
    if (!c) PK.sideMode = PK.ctx.mode;             // merken, ob rechts oder links (fuer das Umschalten)
    $('pg-peek').classList.toggle('center', c); $('pg-peek').classList.toggle('left', PK.ctx.mode === 'left');
    $('peek-mode').textContent = c ? '◨' : '▣'; $('peek-mode').title = c ? T('Als Seitenansicht (rechts) anzeigen') : T('Mittig anzeigen');
  }
  function openPeek(id, ctx) {
    // Ausloeser merken (Fokus nach dem Schliessen zurueck), Fokus in den Rahmen (Esc/Tastatur wirken dort; Testlabor 2.11.)
    var a = document.activeElement;
    if (!PK.id) {
      PK.ret = a && a !== document.body && !$('pg-peek').contains(a) ? a : null;
      var rw = PK.ret && PK.ret.closest && PK.ret.closest('[data-id]');            // Ansicht zeichnet nach dem Schliessen neu
      PK.retSel = rw && PK.ret.classList.length ? (rw === PK.ret ? '.' + PK.ret.classList[0] + '[data-id="' + rw.dataset.id + '"]'   // Karte/Zeile selbst (A11Y-21)
        : '[data-id="' + rw.dataset.id + '"] .' + PK.ret.classList[0]) : null;
    }
    PK.id = id; PK.ctx = ctx || PK.ctx;
    $('pg-peek').hidden = false; peekModeUI();
    var db = byId(PK.ctx.dbId); $('peek-crumb').textContent = db ? (ti(db.icon) ? ti(db.icon) + ' ' : '') + label(db) : '';
    var i = PK.ctx.ids.indexOf(id); $('peek-prev').disabled = i <= 0; $('peek-next').disabled = i < 0 || i >= PK.ctx.ids.length - 1;
    var f = $('peek-frame');
    peekFocus();
    if (f.dataset.loaded) {
      try { f.contentWindow.location.hash = '#' + id; f.contentWindow.postMessage({ hk: 'peek-shown' }, location.origin); return Promise.resolve(); } catch (x) { /* neu laden */ }
    }
    f.dataset.loaded = '1'; f.src = '/notes?embed=1#' + id;
    return Promise.resolve();
  }
  function peekFocus() {                       // Fokus in den Rahmen, ausser er hat ihn schon (Titel/Editor einer neuen Zeile)
    try { var f = $('peek-frame'); if (document.activeElement !== f) f.focus(); } catch (x) { /* egal */ }
  }
  $('peek-frame').addEventListener('load', function () { if (PK.id && !$('pg-peek').contains(document.activeElement)) peekFocus(); });
  function peekGone() {                        // Peek zu: Fokus zurueck zum Ausloeser (sofern noch da und sichtbar)
    var r = PK.ret, sel = PK.retSel; PK.ret = PK.retSel = null; PK.id = null; $('pg-peek').hidden = true;
    try { $('peek-frame').contentWindow.postMessage({ hk: 'peek-hidden' }, location.origin); } catch (x) { /* Rahmen weg */ }
    function free() { var a = document.activeElement; return !a || a === document.body || a === $('peek-frame') || $('pg-peek').contains(a); }
    function back(x) { if (x && x.isConnected && x.getClientRects().length && free()) { try { x.focus({ preventScroll: true }); } catch (e) { /* egal */ } return true; } return false; }
    back(r); if (!sel) return;
    [150, 600, 1500].forEach(function (ms) {           // Ansicht danach neu gezeichnet: denselben Knopf wieder finden
      setTimeout(function () { var x = null; try { x = document.querySelector(sel); } catch (e) { /* Kennung */ } if (!PK.id && x && document.activeElement !== x) back(x); }, ms);
    });
  }
  function closePeek() {
    if (!PK.id) return Promise.resolve();
    var ctx = PK.ctx, f = $('peek-frame'), flush = Promise.resolve();
    try { var w = f.contentWindow; if (w && w.HKPages && w.HKPages.flush) flush = w.HKPages.flush(); } catch (x) { /* Rahmen noch nicht geladen */ }
    var saved = true;
    return flush.then(function () {}, function (e) {            // Konflikt im Rahmen: offen lassen, damit nichts verloren geht
      if (e && e.message === 'conflict') { HK.toast(T('Speicher-Konflikt im Eintrag – bitte erst dort klären.')); throw e; }
      saved = false;
    }).then(function () {      // ausstehendes Speichern im Rahmen abwarten
      var was = PK.id;
      peekGone();
      // fix27 E4: unveraendert geschlossen -> weg; nur nach erfolgreichem Speichern im Rahmen (sonst sieht der Server
      // eine nicht gespeicherte Eingabe als "unveraendert" und loescht den Eintrag)
      return (saved ? freshDrop(was) : Promise.resolve(false)).then(function (gone) {
        if (gone) loadList();
        if (ctx && ctx.refresh) ctx.refresh();
      });
    });
  }
  function peekStep(d) { var ids = PK.ctx.ids, i = ids.indexOf(PK.id) + d; if (i >= 0 && i < ids.length) openPeek(ids[i], PK.ctx); }
  $('peek-close').addEventListener('click', function () { closePeek(); });
  $('peek-prev').addEventListener('click', function () { peekStep(-1); });
  $('peek-next').addEventListener('click', function () { peekStep(1); });
  $('peek-full').addEventListener('click', function () { var id = PK.id; closePeek().then(function () { openPage(id); }); });
  $('peek-mode').addEventListener('click', function () {
    PK.ctx.mode = PK.ctx.mode === 'center' ? (PK.sideMode || 'side') : 'center'; if (PK.ctx.setMode) PK.ctx.setMode(PK.ctx.mode); peekModeUI();
  });
  document.addEventListener('keydown', function (e) {           // naechster/vorheriger Eintrag wie Notion
    if (!PK.id || !e.ctrlKey || !e.shiftKey || e.metaKey || e.altKey || (e.code !== 'KeyJ' && e.code !== 'KeyK')) return;
    e.preventDefault(); peekStep(e.code === 'KeyJ' ? 1 : -1);
  });
  // Esc im Hauptdokument schliesst den Peek - in der Erfassungsphase: Datenbank-Bloecke isolieren ihre Tasten (isolate,
  // stopPropagation), Esc auf "Oeffnen" in einer Zeile kam sonst nie an (Testlabor 2.11.). Offene Menues/Dialoge zuerst.
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || !PK.id || e.defaultPrevented || e.isComposing) return;
    if (!$('pg-modal').hidden || !$('pg-picker').hidden || !$('pg-qs').hidden || HK.menuOpen() || document.querySelector('.ce-popover--opened, .pm-pop:not([hidden]) > *')) return;
    var a = document.activeElement;
    if (a && a !== document.body && !$('pg-peek').contains(a) && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable)) return;   // Eingabe hat Vorrang
    e.preventDefault(); e.stopPropagation();
    closePeek();
  }, true);
  document.addEventListener('keydown', function (e) {         // Eingabefeld im Hauptdokument ohne eigenes Esc
    if (e.key !== 'Escape' || !PK.id || e.defaultPrevented) return;
    if (!$('pg-modal').hidden || !$('pg-picker').hidden || !$('pg-qs').hidden) return;
    closePeek();
  });
  document.addEventListener('mousedown', function (e) {        // Klicks IM Rahmen kommen hier gar nicht an
    if (!PK.id) return;
    var tg = e.target;
    if ($('pg-peek').querySelector('.peek-panel').contains(tg)) return;
    if (tg.closest && tg.closest('.menu, .modal, .picker, .qs, .toast')) return;
    closePeek();
  });
  window.addEventListener('message', function (e) {             // Esc im Rahmen -> schliessen
    if (e.origin !== location.origin || !PK.id || e.source !== $('peek-frame').contentWindow) return;
    if (e.data && e.data.hk === 'peek-close') closePeek();
    if (e.data && e.data.hk === 'peek-step') peekStep(e.data.d > 0 ? 1 : -1);
    if (e.data && e.data.hk === 'peek-deleted') {                // Eintrag im Peek geloescht: Peek zu, Ansicht auffrischen, Rueckgaengig hier anbieten
      var ctx = PK.ctx, id = e.data.id;
      peekGone();
      if (ctx && ctx.refresh) ctx.refresh();
      loadList();
      HK.toast(T('„{name}“ in den Papierkorb verschoben', { name: e.data.name || T('Eintrag') }), T('Rückgängig'), function () {
        api('POST', '/api/trash/' + id + '/restore').then(loadList).then(function () { if (ctx && ctx.refresh) ctx.refresh(); })
          .catch(function (err) { HK.toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
      });
    }
  });
  // Peek-Rahmen und Live (2.5, Feldfehler: Titelbild/Sperre eines anderen Geraets kam im Peek nie an): static/live.js laeuft
  // im Rahmen nicht (kein zweiter Ereigniskanal je Fenster). Der Rahmen meldet seine Seite selbst als offen (Anwesenheit -
  // nur dann schickt der Server note.changed), das Hauptfenster reicht die Ereignisse dieser Seite herein (peek-remote).
  function peekRemote(ev) {
    try { var w = $('peek-frame').contentWindow; if (w) w.postMessage({ hk: 'peek-remote', ev: ev }, location.origin); } catch (x) { /* Rahmen weg */ }
  }
  if (EMBED) {
    var EP = { id: null, timer: null };
    var epShown = function () { try { var f = window.frameElement; return !f || !f.closest('[hidden]'); } catch (x) { return true; } };
    var epPing = function () {
      var id = EP.id; if (!id || id < 0 || document.hidden || !epShown()) return;
      api('POST', '/api/presence', { note_id: id, editing: false }).then(function (d) {
        var c = S.cur;                                          // ohne Ereignis (Kanal des Hauptfensters weg): wie live.js
        if (d && c && c.id === id && d.rev != null && c.rev != null && d.rev > c.rev) remoteChange({ id: id, rev: d.rev, updated: d.updated, by: d.by });
      }).catch(function () { /* naechster Versuch */ });
    };
    var epLeave = function () {
      var id = EP.id; if (!id || id < 0) return;
      try {
        fetch('/api/presence', { method: 'POST', keepalive: true, credentials: 'same-origin',
                                 headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ note_id: id, leave: true }) });
      } catch (x) { /* egal */ }
    };
    document.addEventListener('hk-page-open', function (e) {
      var id = e.detail && e.detail.id;
      if (EP.id && EP.id !== id) epLeave();
      EP.id = id || null; epPing(); clearInterval(EP.timer); EP.timer = setInterval(epPing, 20000);
    });
    window.addEventListener('pagehide', epLeave);
    window.addEventListener('message', function (e) {
      if (e.origin !== location.origin || e.source !== window.parent || !e.data) return;
      if (e.data.hk === 'peek-remote') remoteChange(e.data.ev);
      else if (e.data.hk === 'peek-hidden') epLeave();
      else if (e.data.hk === 'peek-shown') epPing();
    });
  }
  if (EMBED) {                                                  // ICH bin der Rahmen: Esc an das Peek-Fenster melden
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (!$('pg-modal').hidden || !$('pg-picker').hidden || !$('pg-qs').hidden || document.querySelector('.ce-popover--opened')) return;
      // Tiptap (T4d): offenes Vorschlags- bzw. Block-Menue schliesst zuerst Esc, nicht den Peek (Blockauswahl: pm-struktur.js)
      if (TIPTAP && (document.querySelector('.pm-pop:not([hidden]) > *') || HK.menuOpen())) return;
      window.parent.postMessage({ hk: 'peek-close' }, location.origin);
    });
    document.addEventListener('keydown', function (e) {        // Ctrl+Shift+J/K im Rahmen -> im Peek blaettern
      if (!e.ctrlKey || !e.shiftKey || e.metaKey || e.altKey || (e.code !== 'KeyJ' && e.code !== 'KeyK')) return;
      e.preventDefault(); window.parent.postMessage({ hk: 'peek-step', d: e.code === 'KeyJ' ? 1 : -1 }, location.origin);
    });
  }

  // --- Archiv: Seiten (mit Unterseiten) aus Baum und Suche nehmen, ohne sie zu loeschen -----------
  function anyById(id) { return (S.all || S.pages).find(function (p) { return p.id === id; }) || S.shared.find(function (p) { return p.id === id; }) || null; }
  function archiveBar() {
    var bar = $('pg-archived'); if (bar) bar.remove();
    if (!S.cur || !S.cur.archived) return;
    bar = el('div', 'pg-archived'); bar.id = 'pg-archived'; bar.setAttribute('role', 'status');
    bar.appendChild(el('span', null, T('📦 Diese Seite ist archiviert – sie fehlt im Seitenbaum und in der Suche.')));
    var b = el('button', 'btn', T('Zurückholen')); b.type = 'button'; b.addEventListener('click', function () { setArchived(S.cur.id, false); });
    bar.appendChild(b); $('page').insertBefore(bar, $('page').firstChild);
  }
  function setArchived(id, on) {
    return save().then(function () { return api('POST', '/api/notes/' + id + '/archive', { archived: on }); }).then(function () {
      if (S.cur && S.cur.id === id) S.cur.archived = on;
      return loadList().then(function () {
        archiveBar();
        HK.toast(on ? T('„{name}“ archiviert', { name: label(anyById(id)) }) : T('„{name}“ ist wieder da', { name: label(anyById(id)) }), on ? T('Rückgängig') : null,
                 on ? function () { setArchived(id, false); } : null);
      });
    }).catch(function (err) { HK.toast(T('Nicht geändert: {err}', { err: err.message })); });
  }
  // --- Seite sperren: Schutz vor versehentlichem Bearbeiten (Datenbanken/Aufgaben/Kalender darin bleiben bedienbar)
  function setLocked(on) {
    if (!S.cur) return; var id = S.cur.id;
    (on ? save() : Promise.resolve()).then(function () { return api('PATCH', '/api/notes/' + id, { locked: on }); }).then(function () {
      if (S.cur && S.cur.id === id) { S.cur.locked = on; applyLock(); }
      var p = byId(id); if (p) p.locked = on;
      HK.toast(on ? T('🔒 Seite gesperrt') : T('🔓 Seite entsperrt'));
      if (!on && S.cur && S.cur.id === id && (S.dirtyTitle || S.dirtyBody)) save();     // beim Sperren (423) abgelehnte Eingabe
    }).catch(function (err) { HK.toast(T('Nicht geändert: {err}', { err: err.message })); });
  }
  // --- Veroeffentlichen: Dialog aus dem Seitenmenue, Hinweis "Oeffentlich" im Seitenkopf ------------------------
  // Erst der oeffentliche Name (einmal je Konto, vorgeschlagen und geprueft), dann die Einstellungen der Seite.
  function applyPublic() {
    var c = S.cur, on = !!(c && c.published), via = c && !on ? c.published_via : null;
    var b = $('pg-public'), go = $('pg-public-go');
    if (!b) {
      b = el('button', 'pg-lock-b pg-pub-b'); b.id = 'pg-public'; b.type = 'button';
      b.addEventListener('click', openPublish);
      go = el('a', 'pg-lock-b pg-pub-b pg-pub-go', '↗'); go.id = 'pg-public-go'; go.target = '_blank'; go.rel = 'noopener';
      go.title = T('Öffentliche Seite öffnen'); go.setAttribute('aria-label', T('Öffentliche Seite öffnen'));
      $('pg-state').parentNode.insertBefore(b, $('pg-state'));
      $('pg-state').parentNode.insertBefore(go, $('pg-state'));
    }
    var t = via ? String(via.title || '') : '';
    if (t.length > 28) t = t.slice(0, 27) + '…';
    b.hidden = go.hidden = !(on || via);
    // Symbol + Text getrennt: auf schmalen Bildschirmen bleibt nur "🌐" (sonst schiebt der Hinweis die Kopfzeile
    // ueber den Rand); der volle Text steht dann in aria-label/title
    var full = via ? T('🌐 Öffentlich (über „{title}“)', { title: t }) : T('🌐 Öffentlich'), mm = /^(\S+)\s+([\s\S]+)$/.exec(full);
    b.textContent = '';
    if (mm) { b.appendChild(el('span', 'pg-pub-ic', mm[1])); b.appendChild(el('span', 'pg-pub-l', ' ' + mm[2])); b.setAttribute('aria-label', mm[2]); }
    else { b.textContent = full; b.removeAttribute('aria-label'); }
    b.title = via ? T('Öffentlich als Unterseite von „{title}“ – klicken für Einzelheiten', { title: via.title }) : T('Diese Seite ist öffentlich – klicken für Einstellungen');
    var href = on ? c.public_url : via ? via.url : '';
    if (href) go.href = href; else go.removeAttribute('href');
    go.hidden = go.hidden || !href;
  }
  function pubStatus(box, txt, cls) { box.textContent = txt; box.className = 'hk-status' + (cls ? ' ' + cls : ''); }
  // Feld mit Beschriftung; extra = Knoten unter dem Feld (Fehler/Hinweis direkt am Feld, nicht in einer Statuszeile)
  function pubField(label, node, extra) {
    var l = el('label', 'hk-field'), col = el('div', 'pub-fcol');
    l.appendChild(el('span', null, label)); col.appendChild(node);
    (extra || []).forEach(function (x) { col.appendChild(x); });
    l.appendChild(col); return l;
  }
  // Schalter statt Haekchen: Text links, Schalter rechts (role=switch)
  function pubCheck(label, on, hint) {
    var l = el('label', 'pub-opt'), cb = el('input', 'hk-switch'); cb.type = 'checkbox'; cb.checked = !!on; cb.setAttribute('role', 'switch');
    var tx = el('span', 'pub-opt-tx'); tx.appendChild(el('span', 'pub-opt-t', label)); if (hint) l.hint = tx.appendChild(el('small', 'hk-hint', hint));
    l.appendChild(tx); l.appendChild(cb); l.cb = cb; return l;
  }
  function pubCopy(u) {
    (navigator.clipboard ? navigator.clipboard.writeText(u) : Promise.reject(new Error('x')))
      .then(function () { HK.toast(T('Link kopiert')); }, function () { HK.toast(u); });
  }
  // Teilen nur dort, wo es ueblich ist (Handy/Tablet mit Teilen-Menue des Systems)
  function pubCanShare() { return !!navigator.share && !!window.matchMedia && matchMedia('(pointer: coarse)').matches; }
  function pubBtn(label, fn, cls) { var b = el('button', 'btn' + (cls ? ' ' + cls : ''), label); b.type = 'button'; b.addEventListener('click', fn); return b; }
  function pubLink(u, cls) { var a = HK.urlNode(u, 'a', cls || 'pub-link-a'); a.href = u; a.target = '_blank'; a.rel = 'noopener'; return a; }
  // UX-20: Chip "Oeffentlich" und Seitenmenue "Veroeffentlichen ..." oeffnen den gemeinsamen Dialog im Reiter "Im Web"
  function openPublish() { openShareDlg('web'); }
  // Schritt 1 (einmal je Konto): oeffentlicher Name. Ein Fehler ersetzt den Hilfetext unter dem Feld.
  // hook(ns): meldet dem gemeinsamen Dialog jeden neuen Stand (Zeile "Oeffentlich im Web" im Reiter "Personen")
  function pubName(body, id, st, hook) {
    body.textContent = '';
    var box = el('div', 'pub-dlg'); body.appendChild(box);
    box.appendChild(el('p', null, T('Wähle zuerst deinen öffentlichen Namen. Er steht in jeder Adresse deiner öffentlichen Seiten und ist für alle sichtbar.')));
    var inp = el('input', 'hk-in'); inp.type = 'text'; inp.maxLength = 32; inp.value = st.suggested_name || '';
    inp.autocomplete = 'off'; inp.spellcheck = false; inp.setAttribute('autocapitalize', 'off');
    var row = el('div', 'pub-namerow'), prev = el('span', 'pub-url'), msg = el('span', 'hk-status'), fm = el('p', 'hk-fieldmsg');
    row.appendChild(prev); row.appendChild(msg);
    box.appendChild(pubField(T('Öffentlicher Name'), inp, [row, fm]));
    var setErr = HK.fieldMsg(inp, fm, T('Nicht dein Anmeldename: wähle etwas, das alle sehen dürfen. 2–32 Zeichen, a–z, 0–9, - und _.'));
    var bar = el('div', 'hk-actions'), go = el('button', 'btn btn-primary', T('Weiter')); go.type = 'button'; bar.appendChild(go); box.appendChild(bar);
    var tmr = null, base = location.origin + '/@';
    function check() {
      var v = inp.value.trim().toLowerCase();
      prev.textContent = ''; prev.appendChild(HK.urlNode(base + (v || '…')));
      clearTimeout(tmr); go.disabled = true; pubStatus(msg, ''); setErr('');
      if (!v) return;
      tmr = setTimeout(function () {
        api('PUT', '/api/account/public-name', { name: v, check: true }).then(function (r) {
          if (inp.value.trim().toLowerCase() !== v) return;
          if (r.ok) pubStatus(msg, T('✓ Frei'), 'ok'); else setErr(r.error);
          go.disabled = !r.ok;
        }).catch(function (err) { setErr(err.message); });
      }, 250);
    }
    inp.addEventListener('input', check);
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !go.disabled) { e.preventDefault(); go.click(); } });
    go.addEventListener('click', function () {
      go.disabled = true;
      api('PUT', '/api/account/public-name', { name: inp.value.trim().toLowerCase() }).then(function () {
        return api('GET', '/api/notes/' + id + '/publish');
      }).then(function (ns) { if (hook) hook(ns); pubMain(body, id, ns, hook); })
        .catch(function (err) { pubStatus(msg, ''); setErr(err.message); go.disabled = false; });
    });
    check(); setTimeout(function () { inp.focus(); inp.select(); }, 0);
  }
  // Schritt 2: 1 Schalter -> 2 Link-Karte -> 3 Adresse -> 4 Optionen. UX-21: kein eigener Knopf "Veroeffentlichung
  // beenden" mehr - der Schalter tut dasselbe und fragt beim Ausschalten nach.
  function pubMain(body, id, st, hook) {
    body.textContent = '';
    var box = el('div', 'pub-dlg'); body.appendChild(box);
    var url = '/api/notes/' + id + '/publish';
    if (!st.enabled) box.appendChild(el('p', 'pub-warn', T('Der Admin hat das Veröffentlichen auf diesem Server abgeschaltet – öffentliche Adressen liefern zurzeit „Nicht gefunden“.')));
    // Oeffentlich ueber eine Elternseite ("Unterseiten mit veroeffentlichen"): erklaeren und dorthin verweisen
    var via = el('div', 'pub-via'); box.appendChild(via);
    var gone = el('p', 'pub-note'); box.appendChild(gone);
    // 1 Schalter
    var on = pubCheck(T('Öffentlich'), st.published, T('Jeder mit dem Link kann diese Seite ohne Anmeldung lesen.'));
    on.classList.add('pub-main-sw'); box.appendChild(on);
    // 2 Link-Karte (solange privat: kuenftige Adresse, gedaempft und ohne Link)
    var card = el('div', 'pub-link'); box.appendChild(card);
    // 3 Adresse: Aenderung nur ueber den Knopf, der erst erscheint, wenn die Eingabe abweicht
    var slug = el('input', 'hk-in'); slug.type = 'text'; slug.maxLength = 60; slug.value = st.slug || '';
    slug.autocomplete = 'off'; slug.spellcheck = false; slug.setAttribute('autocapitalize', 'off');
    var sbtn = el('button', 'btn btn-primary', T('Adresse ändern')); sbtn.type = 'button';
    var srow = el('div', 'pub-slug'); srow.appendChild(slug); srow.appendChild(sbtn);
    var sfm = el('p', 'hk-fieldmsg');
    var adr = pubField(T('Adresse'), srow, [sfm]); box.appendChild(adr);
    var setSlugErr = HK.fieldMsg(slug, sfm, '');
    // 4 Optionen (solange privat mit Ueberschrift: gelten erst beim Veroeffentlichen)
    var opts = el('div', 'pub-opts'), oh = el('div', 'pub-opts-h', T('Gilt, sobald die Seite öffentlich ist')); opts.appendChild(oh);
    var ch = pubCheck(T('Unterseiten mit veröffentlichen'), st.children, T('Unterseiten (und Einträge von Datenbanken) dieser Seite sind dann ebenfalls öffentlich.'));
    var ix = pubCheck(T('Suchmaschinen erlauben'), st.indexable, T('Sonst bitten wir Suchmaschinen, die Seite nicht aufzunehmen.'));
    var pr = pubCheck(T('Als Profilseite (/@name)'), st.profile, T('Erscheint unter deiner Profiladresse – höchstens eine Seite.'));
    // Geteilt mit "Bearbeiten": neue Unterseiten/Bilder dieser Personen sind sofort oeffentlich
    var chw = el('p', 'pub-note pub-warn pub-edit-warn', T('Auch Unterseiten und Bilder, die Personen mit ‚Bearbeiten‘ anlegen, werden sofort öffentlich.'));
    function drawChw() { chw.hidden = !(st.shared_edit && ch.cb.checked); }
    ch.cb.addEventListener('change', drawChw); drawChw();
    [ch, chw, ix, pr].forEach(function (x) { opts.appendChild(x); }); box.appendChild(opts);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); box.appendChild(msg);
    box.appendChild(el('p', 'hk-hint', T('Öffentlicher Name: @{name} – ändern unter Einstellungen → Profil.', { name: st.name })));
    function newSlug() { return slug.value.trim().toLowerCase(); }
    function drawCard() {
      card.textContent = '';
      var pub = !!st.published;
      card.classList.toggle('is-future', !pub);
      if (!pub) {
        var fu = HK.urlNode((st.profile_url || location.origin + '/@' + st.name) + '/' + (newSlug() || '…'), 'span', 'pub-link-a pub-link-future');
        fu.setAttribute('aria-disabled', 'true'); card.appendChild(fu);
        return;
      }
      card.appendChild(pubLink(st.url));
      var lbar = el('div', 'hk-actions');
      lbar.appendChild(pubBtn(T('Link kopieren'), function () { pubCopy(st.url); }, 'pub-copy'));
      var op = el('a', 'btn', T('Öffnen')); op.href = st.url; op.target = '_blank'; op.rel = 'noopener'; lbar.appendChild(op);
      if (pubCanShare()) {
        lbar.appendChild(pubBtn(T('Link senden …'), function () {
          navigator.share({ url: st.url, title: (S.cur && S.cur.id === id && S.cur.title) || '' }).catch(function () { /* abgebrochen */ });
        }));
      }
      card.appendChild(lbar);
      if (st.profile && st.profile_url) {                    // Profilseite: zweite Zeile mit der Profiladresse
        var prow = el('div', 'pub-prof');
        prow.appendChild(el('span', 'pub-prof-l', T('Profiladresse') + ':'));
        prow.appendChild(pubLink(st.profile_url));
        prow.appendChild(pubBtn(T('Kopieren'), function () { pubCopy(st.profile_url); }, 'pub-copy-prof'));
        card.appendChild(prow);
      }
    }
    function draw() {
      var v = st.published_via, pub = !!st.published, viaOnly = !!v && !pub;
      on.cb.checked = pub; on.cb.disabled = !st.enabled && !pub;
      via.textContent = ''; via.hidden = !viaOnly;
      if (viaOnly) {
        via.appendChild(el('p', null, T('Diese Seite ist bereits öffentlich: „{title}“ ist mit Unterseiten veröffentlicht.', { title: v.title })));
        via.appendChild(pubLink(v.url));
        var vb = el('div', 'hk-actions');
        vb.appendChild(pubBtn(T('Link kopieren'), function () { pubCopy(v.url); }));
        vb.appendChild(pubBtn(T('„{title}“ öffnen', { title: v.title }), function () { closeModal(); openPage(v.note_id); }));
        via.appendChild(vb);
        via.appendChild(el('p', 'hk-hint', T('Privat wird sie erst, wenn dort „Unterseiten mit veröffentlichen“ aus ist oder die Seite verschoben wird.')));
      }
      on.querySelector('.pub-opt-t').textContent = viaOnly ? T('Zusätzlich unter eigener Adresse veröffentlichen') : T('Öffentlich');
      gone.hidden = pub || !st.withdrawn_at;
      if (!gone.hidden) {
        var when = fVer.format(new Date(st.withdrawn_at * 1000));
        gone.textContent = st.withdrawn_by === 'admin'
          ? T('Vom Admin zurückgezogen am {when}. Adresse und Einstellungen sind gemerkt – du kannst die Seite wieder veröffentlichen.', { when: when })
          : T('Veröffentlichung beendet am {when}. Adresse und Einstellungen sind gemerkt und gelten beim erneuten Veröffentlichen wieder.', { when: when });
        gone.className = 'pub-note' + (st.withdrawn_by === 'admin' ? ' pub-warn' : '');
      }
      // Ueber die Elternseite: Adresse und Optionen erst, wenn "Zusaetzlich ..." an ist
      card.hidden = adr.hidden = opts.hidden = viaOnly;
      oh.hidden = pub; opts.classList.toggle('is-pending', !pub);
      drawCard(); drawChw();
      var changed = pub && newSlug() !== st.slug;
      sbtn.hidden = !changed;
      setSlugErr.hint(changed ? T('Wird erst mit „Adresse ändern“ übernommen.') : '');
      var po = st.profile_other;
      pr.hint.textContent = po ? T('Ersetzt die bisherige Profilseite „{title}“.', { title: po.title })
        : T('Erscheint unter deiner Profiladresse – höchstens eine Seite.');
      if (st.home && !msg.textContent) pubStatus(msg, T('Diese Seite ist die Startseite für Besucher.'));
    }
    function sync(ns) {
      st = ns;
      if (S.cur && S.cur.id === id) { S.cur.published = !!ns.published; S.cur.public_url = ns.url; S.cur.published_via = ns.published_via; applyPublic(); }
      if (hook) hook(ns);
    }
    function put(data, done) {
      if (!st.enabled) { pubStatus(msg, T('Veröffentlichen ist auf diesem Server abgeschaltet.'), 'err'); draw(); return; }
      api('PUT', url, data).then(function (ns) {
        sync(ns); setSlugErr('');
        if (data.slug !== undefined && ns.slug) slug.value = ns.slug;
        pubStatus(msg, ns.replaced_profile ? T('✓ Gespeichert – ersetzt die bisherige Profilseite „{title}“.', { title: ns.replaced_profile.title })
          : (done || T('✓ Gespeichert')), 'ok');
        draw();
      }).catch(function (err) {
        // Fehler zur Adresse direkt am Feld, alles andere in der Statuszeile
        if (data.slug !== undefined && (!st.published || data.slug !== st.slug)) { pubStatus(msg, ''); setSlugErr(err.message); slug.focus(); }
        else pubStatus(msg, err.message, 'err');
        draw();
      });
    }
    function stop() {
      HK.ask({ title: T('Veröffentlichung beenden?'), text: T('Der Link funktioniert danach nicht mehr.'), ok: T('Beenden'), danger: true }).then(function (yes) {
        if (!yes) { draw(); return; }
        api('DELETE', url).then(function (ns) {
          sync(ns); pubStatus(msg, ''); draw();          // Zustand steht genau einmal da: "Veroeffentlichung beendet am ..."
        }).catch(function (err) { pubStatus(msg, err.message, 'err'); draw(); });
      });
    }
    function changeSlug() {
      var v = newSlug(); if (!st.published || v === st.slug) return;
      HK.ask({ title: T('Adresse ändern?'), ok: T('Adresse ändern'),
               text: HK.fmtNodes(T('Der bisherige Link {url} funktioniert danach nicht mehr.'), { url: HK.urlNode(st.url) }) }).then(function (yes) {
        if (yes) put({ slug: v }, T('✓ Neue Adresse gespeichert')); else slug.focus();
      });
    }
    on.cb.addEventListener('change', function () {
      if (on.cb.checked) put({ slug: newSlug(), children: ch.cb.checked, indexable: ix.cb.checked, profile: pr.cb.checked }); else stop();
    });
    [['children', ch], ['indexable', ix], ['profile', pr]].forEach(function (x) {
      x[1].cb.addEventListener('change', function () { if (st.published) { var d = {}; d[x[0]] = x[1].cb.checked; put(d); } });
    });
    slug.addEventListener('input', function () { pubStatus(msg, ''); setSlugErr(''); draw(); });
    slug.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); changeSlug(); } });
    sbtn.addEventListener('click', changeSlug);
    draw();
  }

  // Gesperrt (Eigentuemer) oder nur Lesen/Kommentieren (Freigabe): derselbe Schutz - der Editor bleibt lesbar, Eingaben gehen nicht
  function applyLock() {
    var on = !!(S.cur && S.cur.locked), ro = readOnly();
    document.body.classList.toggle('pg-locked', ro);
    document.body.classList.toggle('pg-ro', roRole());
    document.body.classList.toggle('pg-lock-on', on);        // gesperrt: in Datenbank-Bloecken kein "Neu", keine Ansichts-Einstellungen
    // Seite einer anderen Saga-Instanz: nur Titel und Inhalt aenderbar (kein Symbol, Titelbild, keine Tags)
    document.body.classList.toggle('pg-remote', !!S.cur && remoteId(S.cur.id) && !remCap(S.cur, 'db'));   // aeltere Gegenstelle: nur Titel/Inhalt
    $('pg-title').readOnly = ro;
    if (S.editor && S.editor.setEditable) S.editor.setEditable(!ro);      // Tiptap: editable an/aus
    var b = $('pg-lock');
    if (!b) {
      // Entscheidung des Maintainers: nur ein stilles Linien-Schloss (Design-Entwurf b), Eigentuemer sieht beim Ueberfahren das offene Schloss
      b = el('button', 'pg-head-b'); b.id = 'pg-lock'; b.type = 'button';
      b.appendChild(HK.icon('lock', 16));
      var un = HK.icon('unlock', 16); un.classList.add('pg-lock-un'); b.appendChild(un);
      b.addEventListener('click', function () { if (isOwner()) setLocked(false); else lockHint(); });
      $('pg-state').after(b);                                   // direkt vor den Kopfknoepfen (nicht vor dem unsichtbaren Speicherstatus)
    }
    var own = isOwner();
    b.hidden = !on || roRole(); b.classList.toggle('own', own);
    b.setAttribute('aria-label', T('Gesperrt'));
    b.title = own ? T('Seite ist gesperrt – klicken zum Entsperren') : T('Der Eigentümer hat die Seite gesperrt');
  }
  var LOCK_OK = '.embed-db, .embed-cal, .embed-tasks, .btnrow';      // bleibt auf gesperrten Seiten bedienbar
  function lockBlocked(e) {
    if (!readOnly()) return false;
    var tg = e.target; if (!tg || !tg.closest) return false;
    if (!$('pg-editor').contains(tg) || tg.closest(roRole() ? '.embed-db' : LOCK_OK)) return false;   // nur Lesen: auch Schaltflaechen nicht
    return true;
  }
  var lockHintT = 0;
  function lockHint() {
    var n = Date.now(); if (n - lockHintT <= 2500) return; lockHintT = n;
    if (roRole()) HK.toast(role() === 'comment' ? T('💬 Du kannst diese Seite lesen und kommentieren, aber nicht bearbeiten.') : T('👁 Du kannst diese Seite nur lesen.'));
    else if (!isOwner()) HK.toast(T('🔒 Der Eigentümer hat diese Seite gesperrt.'));
    else HK.toast(T('🔒 Seite ist gesperrt – oben auf das Schloss klicken zum Bearbeiten'));
  }

  // --- Teilen (1.3): Kopfzeile fuer fremde Seiten, Knopf "Teilen" (nur Eigentuemer), Dialog -------------------------
  function applyShare() {
    var c = S.cur, bar = $('pg-sharedby');
    $('pg-share').hidden = !c || !isOwner() || EMBED;
    // Seiten-Chat (1.5): nur auf geteilten Seiten; Seiten anderer Server (2.3), wenn ihr Server Gruppen-Chats kann
    if ($('pg-chat')) $('pg-chat').hidden = !c || EMBED || !(c.shared || foreign()) || !remCap(c, 'chatgroups');
    $('pg-share').classList.toggle('on', !!(c && c.shared));
    $('pg-share').title = c && c.shared ? T('Geteilt – Freigaben verwalten') : T('Mit Personen oder Gruppen teilen');
    if (bar) bar.remove();
    if (!c || !foreign()) return;
    // Etikett UNTER dem Titel (darunter "Zuletzt geaendert von ..."), Sekundaertext wie die Zeile darunter
    bar = el('div', 'pg-sharedby'); bar.id = 'pg-sharedby'; bar.setAttribute('role', 'note');
    bar.appendChild(grpIc('pg-sb-ic'));
    bar.appendChild(HK.fmtNodes(T('Geteilt von {name}'), { name: el('b', null, (c.owner || {}).name || '') }));
    bar.appendChild(el('span', 'pg-sb-sep', '·'));
    bar.appendChild(el('span', 'pg-sb-role pg-sb-' + role(), ROLE_YOU[role()] || ''));
    $('pg-title').after(bar);
    var m = $('pg-meta'); if (m) bar.after(m);
  }
  // Wer hat angelegt / zuletzt geaendert (nur, wenn es nicht man selbst war) - direkt unter Titel bzw. Etikett
  function applyMeta() {
    var c = S.cur, m = $('pg-meta'); if (m) m.remove();
    if (!c) return;
    var parts = [];
    if (c.created_by && !c.created_by.me) parts.push(T('Angelegt von {name}', { name: c.created_by.name }));
    if (c.updated_by && !c.updated_by.me && c.updated_by.name && c.updated)
      parts.push(T('Zuletzt geändert von {name} · {when}', { name: c.updated_by.name, when: HK.relTime(c.updated - Date.now() / 1000) }));
    if (!parts.length) return;
    m = el('div', 'pg-meta', parts.join(' · ')); m.id = 'pg-meta';
    if (c.updated) m.title = fVer.format(new Date(c.updated * 1000));
    ($('pg-sharedby') || $('pg-title')).after(m);
  }
  $('pg-share').addEventListener('click', function () { openShare(); });
  if ($('pg-chat')) $('pg-chat').addEventListener('click', function () {
    if (!S.cur) return;
    if (window.HKChatDock) { HKChatDock.open('p' + S.cur.id, { focus: true }); return; }   // 2.5: Chat zur Seite im Seitenpanel
    var w = window.open('/chats#p' + S.cur.id, 'hk-chats'); if (w) w.focus();
  });
  // 2.5: "In Chat teilen" - Chat waehlen, der Verweis steht dann in der Eingabe (Senden bleibt bei der Person)
  function chatShareItem(m, c) {
    if (!window.HKChatDock || !c || !(c.id > 0)) return;
    m.appendChild(HK.menuItem(T('In Chat teilen …'), function () { HKChatDock.share({ id: c.id, title: c.title || T('Unbenannt') }); }, { ic: 'send' }));
  }
  function openShare() { openShareDlg('people'); }
  // --- UX-20: EIN Dialog "Teilen" mit zwei Reitern "Personen" | "Im Web" (wie Notion) ------------------------------
  // Beide Staende werden zusammen geladen; was nicht geladen werden darf/kann, ist als Reiter deaktiviert (mit Grund).
  // Fokusfalle und Rueckgabe an den Ausloeser (Kopfzeile, Chip oder Seitenmenue) uebernimmt openModal/closeModal.
  function openShareDlg(tab) {
    if (!S.cur) return;
    if (tab === 'people' && !isOwner()) return;               // wie bisher: Teilen nur fuer den Eigentuemer
    var id = S.cur.id;
    function load(u) { return api('GET', u).then(function (d) { return { st: d }; }, function (err) { return { err: err }; }); }
    Promise.all([
      isOwner() ? load('/api/notes/' + id + '/shares') : Promise.resolve({ err: new Error(T('Nur der Eigentümer kann diese Seite teilen.')) }),
      load('/api/notes/' + id + '/publish')
    ]).then(function (r) {
      var want = r[tab === 'web' ? 1 : 0];
      if (r[0].err && r[1].err) { HK.toast(T('Nicht geladen: {err}', { err: want.err.message })); return; }
      if (!S.cur || S.cur.id !== id) return;
      openModal(T('Teilen'), function (body) { shareDlg(body, id, r[0], r[1], want.err ? (tab === 'web' ? 'people' : 'web') : tab); }, true);
    });
  }
  function shareDlg(body, id, rs, rp, tab) {
    var tl = el('div', 'shp-tabs'); tl.setAttribute('role', 'tablist'); tl.setAttribute('aria-label', T('Teilen'));
    var off = el('p', 'shp-off'); off.hidden = true;
    body.appendChild(tl); body.appendChild(off);
    var defs = [['people', T('Personen'), rs], ['web', T('Im Web'), rp]], tabs = {}, panels = {};
    defs.forEach(function (d) {
      var b = el('button', 'shp-tab', d[1]); b.type = 'button'; b.id = 'shp-tab-' + d[0];
      b.setAttribute('role', 'tab'); b.setAttribute('aria-controls', 'shp-panel-' + d[0]);
      var p = el('div', 'shp-panel'); p.id = 'shp-panel-' + d[0]; p.setAttribute('role', 'tabpanel'); p.setAttribute('aria-labelledby', b.id);
      p.hidden = d[0] !== tab;                               // vor dem Aufbau: verborgene Felder holen sich keinen Fokus
      if (d[2].err) {
        b.setAttribute('aria-disabled', 'true'); b.title = d[2].err.message;
        off.hidden = false; off.textContent = T('„{tab}“ ist nicht verfügbar: {err}', { tab: d[1], err: d[2].err.message });
      }
      b.addEventListener('click', function () { pick(d[0], false); });
      tl.appendChild(b); body.appendChild(p); tabs[d[0]] = b; panels[d[0]] = p;
    });
    function ok(k) { return tabs[k].getAttribute('aria-disabled') !== 'true'; }
    function pick(k, focus) {
      if (!ok(k)) return;
      tab = k;
      Object.keys(tabs).forEach(function (x) {
        var on = x === k;
        tabs[x].setAttribute('aria-selected', on ? 'true' : 'false'); tabs[x].tabIndex = on ? 0 : -1; panels[x].hidden = !on;
      });
      if (focus) tabs[k].focus();
    }
    // Pfeiltasten (und Pos1/Ende) zwischen den Reitern; deaktivierte werden uebersprungen
    tl.addEventListener('keydown', function (e) {
      var ks = Object.keys(tabs).filter(ok), i = ks.indexOf(tab), n = null;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') n = ks[(i + 1) % ks.length];
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') n = ks[(i - 1 + ks.length) % ks.length];
      else if (e.key === 'Home') n = ks[0];
      else if (e.key === 'End') n = ks[ks.length - 1];
      if (n == null) return;
      e.preventDefault(); pick(n, true);
    });
    // Reiter "Personen": oben die Zeile "Oeffentlich im Web - aendern", solange die Seite (auch ueber eine Elternseite) oeffentlich ist
    var web = el('div', 'shp-web'), inner = el('div');
    panels.people.appendChild(web); panels.people.appendChild(inner);
    function drawWeb(ps) {
      var c = S.cur && S.cur.id === id ? S.cur : {};
      var pub = ps ? !!ps.published : !!c.published, via = ps ? ps.published_via : c.published_via;
      web.textContent = ''; web.hidden = !(pub || via);
      if (web.hidden) return;
      web.appendChild(el('span', 'shp-web-ic', '🌐'));
      web.appendChild(el('span', 'shp-web-t', pub ? T('Öffentlich im Web') : T('Öffentlich über „{title}“', { title: (via && via.title) || T('Unbenannt') })));
      if (ok('web')) {
        var ch = el('button', 'linkbtn shp-web-go', T('ändern')); ch.type = 'button';
        ch.setAttribute('aria-label', T('Veröffentlichung ändern'));
        ch.addEventListener('click', function () { pick('web', true); });
        web.appendChild(ch);
      }
    }
    drawWeb(rp.st);
    if (rs.st) shareMain(inner, id, rs.st);
    if (rp.st) (rp.st.name ? pubMain : pubName)(panels.web, id, rp.st, drawWeb);
    pick(tab, false);
    // Ohne eigenes Eingabefeld (z. B. Reiter "Im Web"): Fokus auf den aktiven Reiter statt auf "Schliessen"
    setTimeout(function () { if (!panels[tab].contains(document.activeElement)) tabs[tab].focus(); }, 0);
  }
  function roleSelect(cur, label_) {
    var s = el('select', 'hk-in sh-role'); s.setAttribute('aria-label', label_);
    ['view', 'comment', 'edit'].forEach(function (r) { var o = el('option', null, ROLE_NAME[r]); o.value = r; s.appendChild(o); });
    s.value = cur || 'view'; return s;
  }
  function viaLabel(v) { return v.type === 'group' ? v.name : T('„{title}“', { title: v.title || T('Unbenannt') }); }
  function shareMain(body, id, st) {
    body.textContent = '';
    var box = el('div', 'pub-dlg sh-dlg'); body.appendChild(box);
    if (!st.enabled) box.appendChild(el('p', 'pub-warn', T('Der Admin hat das Teilen auf diesem Server abgeschaltet – Freigaben wirken zurzeit nicht.')));
    if (!st.shareable) box.appendChild(el('p', 'pub-warn', T('Archivierte Seiten und Vorlagen lassen sich nicht teilen.')));
    // Suchen + Rolle + Treffer
    var row = el('div', 'sh-add'), inp = el('input', 'hk-in sh-q'); inp.type = 'search'; inp.maxLength = 60; inp.autocomplete = 'off';
    inp.placeholder = T('Person oder Gruppe suchen'); inp.setAttribute('aria-label', T('Person oder Gruppe suchen'));
    inp.setAttribute('role', 'combobox'); inp.setAttribute('aria-expanded', 'false'); inp.setAttribute('aria-controls', 'sh-hits');
    var rsel = roleSelect('view', T('Rolle für neue Freigabe'));
    var wrap = el('div', 'sh-addwrap');                     // Treffer als Liste UEBER dem Dialog (kein Verschieben beim Klicken)
    // UX-22: sichtbarer Knopf "Einladen" - aktiv, sobald ein eindeutiger Vorschlag da ist (einziger Treffer, genauer
    // Name oder per Pfeiltaste gewaehlt); Klick auf einen Vorschlag laedt wie bisher direkt ein
    var inv = el('button', 'btn btn-primary sh-invite', T('Einladen')); inv.type = 'button'; inv.disabled = true;
    row.appendChild(inp); row.appendChild(rsel); row.appendChild(inv); wrap.appendChild(row); box.appendChild(wrap);
    var fm = el('p', 'hk-fieldmsg'); box.appendChild(fm);
    // Bei 1-2 Zeichen sucht der Server nur genaue Treffer (kurze Namen wie "hd") - Hinweis direkt am Feld; sonst hoechstens der Gruppen-Hinweis
    var scopeHint = st.scope ? T('Nur Personen aus deinen Gruppen.') : st.federation ? T('Andere Saga-Instanzen: name@server eingeben.') : '';
    var setErr = HK.fieldMsg(inp, fm, scopeHint);
    function lenHint(q) { setErr.hint(q.length && q.length < 3 ? (st.scope ? T('Nur Personen aus deinen Gruppen. Bei 1–2 Zeichen nur genaue Treffer.') : T('Bei 1–2 Zeichen nur genaue Treffer.')) : scopeHint); }
    var help = el('p', 'sh-help'); box.appendChild(help);                 // was die gewaehlte Rolle darf
    var chips = el('div', 'sh-chips'); box.appendChild(chips);             // leeres Suchfeld: eigene Gruppen als Chips
    var hits = el('div', 'sh-hits'); hits.id = 'sh-hits'; hits.setAttribute('role', 'listbox'); hits.hidden = true; wrap.appendChild(hits);
    // Liste der Freigaben
    var lh = el('div', 'pub-opts-h', T('Zugriff')); box.appendChild(lh);
    box.appendChild(el('p', 'sh-note', T('Unterseiten und Einträge kommen mit.')));
    var list = el('ul', 'sh-list'); box.appendChild(list);
    var inh = el('div', 'sh-inh'); box.appendChild(inh);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); box.appendChild(msg);
    // Link zur Seite (oeffnet sie fuer alle mit Zugriff)
    var link = location.origin + '/notes#' + id, lc = el('div', 'pub-link sh-link');
    lc.appendChild(HK.urlNode(link, 'span', 'pub-link-a'));
    var lb = el('div', 'hk-actions'); lb.appendChild(pubBtn(T('Link kopieren'), function () { pubCopy(link); })); lc.appendChild(lb);
    box.appendChild(lc); box.appendChild(el('p', 'hk-hint sh-link-h', T('Der Link öffnet die Seite für alle, die Zugriff haben.')));
    var url = '/api/notes/' + id + '/shares', tmr = null, seq = 0, last = null;
    function hideHits() { hits.hidden = true; inp.setAttribute('aria-expanded', 'false'); }
    // Trefferliste schliessen, sobald Fokus oder Klick woanders hin geht (auch Titel/Rand des Dialogs)
    $('pg-modal').addEventListener('mousedown', function (e) { if (!row.contains(e.target) && !hits.contains(e.target)) hideHits(); });
    box.addEventListener('focusout', function () { setTimeout(function () { var a = document.activeElement; if (a !== inp && !hits.contains(a)) hideHits(); }, 0); });
    function drawHelp() { help.textContent = ROLE_HELP[rsel.value] || ''; }
    rsel.addEventListener('change', function () { drawHelp(); if (last && !hits.hidden) hitList(last); drawChips(); });
    function sync(ns) {
      st = ns; var has = !!(ns.shares || []).length;
      if (S.cur && S.cur.id === id) { S.cur.shared = has; applyShare(); }
      var p = S.pages.find(function (x) { return x.id === id; }); if (p) { p.shared = has; renderTree(); }
      draw(); drawChips();
    }
    function put(type, target, r, done, li) {
      return api('PUT', url, { type: type, target: target, role: r }).then(function (ns) { sync(ns); pubStatus(msg, done || T('✓ Gespeichert'), 'ok'); })
        .catch(function (err) { pubStatus(msg, ''); if (li) itemErr(li, err.message); else setErr(err.message); });
    }
    function itemErr(li, text) {                     // Fehler direkt am Eintrag (nicht unten in der Statuszeile)
      var e = li.querySelector('.sh-err'); if (!e) { e = el('small', 'sh-err'); e.setAttribute('role', 'alert'); li.appendChild(e); }
      e.textContent = text;
    }
    function isGrp(type) { return type === 'group' || type === 'remote_group'; }
    function avatar(type, name, url) {
      var a = el('span', 'sh-av' + (isGrp(type) ? ' sh-av-g' : '') + (type === 'remote' || type === 'remote_group' ? ' sh-av-r' : ''),
                 isGrp(type) ? '' : (name || '?').charAt(0).toUpperCase());
      if (isGrp(type)) a.appendChild(grpIc());
      a.setAttribute('aria-hidden', 'true');
      return isGrp(type) ? a : HK.avatarImg(a, url, 30);      // Profilbild ueber den Initialen (falls vorhanden)
    }
    function who(x) {
      var li = el('li', 'sh-item'); li.appendChild(avatar(x.type, x.name, x.avatar));
      var tx = el('span', 'sh-who'); tx.appendChild(el('span', 'sh-name', x.name || x.target));
      var sub = x.type === 'remote' ? T('Andere Saga-Instanz')               // Name enthaelt schon name@server
        : x.type === 'remote_group' ? T('Gruppe auf einer anderen Saga-Instanz')
        : x.type !== 'group' ? T('Person') : x.members == null ? T('Gruppe')      // 2.4 (W4): nie den Anmeldenamen
        : x.members === 1 ? T('Gruppe · 1 Person') : T('Gruppe · {n} Personen', { n: x.members });
      tx.appendChild(el('small', 'sh-sub', sub)); li.appendChild(tx);
      return li;
    }
    function draw() {
      list.textContent = '';
      var on = (S.cur && S.cur.id === id && S.cur.owner) ? S.cur.owner.name : '';
      var me = el('li', 'sh-item sh-owner'); me.appendChild(avatar('user', on || T('Du'), on ? S.cur.owner.avatar : null));
      var mt = el('span', 'sh-who'); mt.appendChild(el('span', 'sh-name', on ? T('{name} (du)', { name: on }) : T('Du')));
      mt.appendChild(el('small', 'sh-sub', T('Eigentümer'))); me.appendChild(mt);
      list.appendChild(me);
      (st.shares || []).forEach(function (x) {
        var li = who(x), sel = roleSelect(x.role, T('Rolle von {name}', { name: x.name }));
        var top = (x.via || [])[0];
        if (x.type === 'user' && top && RANK[top.role] > RANK[x.role]) {     // ueber eine Gruppe/Seite darueber mehr Rechte
          var v = el('small', 'sh-via', T('(über {via}: {role})', { via: viaLabel(top), role: ROLE_NAME[top.role] }));
          li.querySelector('.sh-who').appendChild(v);
        }
        sel.addEventListener('change', function () { put(x.type, x.target, sel.value, T('✓ Rolle geändert'), li); });
        var rm = el('button', 'icon-btn sh-rm', '×'); rm.type = 'button'; rm.title = T('Freigabe entfernen'); rm.setAttribute('aria-label', T('Freigabe für {name} entfernen', { name: x.name }));
        rm.addEventListener('click', function () {
          var text = top ? T('{name} behält über {via} die Rolle {role}.', { name: x.name, via: viaLabel(top), role: ROLE_NAME[top.role] })
            : isGrp(x.type) ? T('Die Gruppe {name} verliert sofort den Zugriff auf diese Seite und ihre Unterseiten.', { name: x.name })
            : T('{name} verliert sofort den Zugriff auf diese Seite und ihre Unterseiten.', { name: x.name });
          HK.ask({ title: T('Freigabe entfernen?'), text: text, ok: T('Entfernen'), danger: true }).then(function (yes) {
            if (!yes) return;
            api('DELETE', url + '?type=' + encodeURIComponent(x.type) + '&target=' + encodeURIComponent(x.target))
              .then(function (ns) { sync(ns); pubStatus(msg, T('✓ Freigabe entfernt'), 'ok'); })
              .catch(function (err) { itemErr(li, err.message); });
          });
        });
        li.appendChild(sel); li.appendChild(rm); list.appendChild(li);
      });
      if (!(st.shares || []).length) list.appendChild(el('li', 'sh-empty', T('Noch mit niemandem geteilt. Suche oben nach einer Person oder Gruppe.')));
      inh.textContent = '';
      if ((st.inherited || []).length) {
        inh.appendChild(el('div', 'pub-opts-h', T('Über übergeordnete Seiten')));
        inh.appendChild(el('p', 'sh-note', T('Diese Freigaben gelten auch hier. Ändern kannst du sie auf der übergeordneten Seite.')));
        var ul = el('ul', 'sh-list');
        st.inherited.forEach(function (x) {
          var li = who(x); li.classList.add('sh-inherited');
          li.appendChild(el('span', 'sh-role-l', ROLE_NAME[x.role] || ''));
          var from = el('button', 'linkbtn sh-from', T('über „{title}“', { title: x.title })); from.type = 'button';
          from.title = T('Zur übergeordneten Seite');
          from.addEventListener('click', function () { closeModal(); openPage(x.note_id).then(openShare); });
          li.appendChild(from); ul.appendChild(li);
        });
        inh.appendChild(ul);
      }
    }
    function taken() { var o = {}; (st.shares || []).forEach(function (x) { o[x.type + ':' + x.target] = x.role; }); return o; }
    function drawChips() {
      chips.textContent = '';
      var gs = st.groups || [];
      chips.hidden = !gs.length || !!inp.value.trim() || inp.disabled;
      if (chips.hidden) return;
      chips.appendChild(el('span', 'sh-chips-l', T('Deine Gruppen:')));
      var tk = taken();
      gs.forEach(function (g) {
        // hat schon Zugriff: Haken im Chip (nicht nur Farbe); sonst einfarbiges Gruppen-Symbol
        var b = el('button', 'sh-chip' + (tk['group:' + g] ? ' on' : '')); b.type = 'button';
        if (tk['group:' + g]) b.appendChild(el('span', 'sh-chip-ok', '✓')); else b.appendChild(grpIc());
        b.appendChild(el('span', null, g));
        b.title = tk['group:' + g] ? T('hat Zugriff: {role}', { role: ROLE_NAME[tk['group:' + g]] }) : T('als {role} hinzufügen', { role: ROLE_NAME[rsel.value] });
        b.addEventListener('click', function () { put('group', g, rsel.value, T('✓ Geteilt mit {name} ({role})', { name: g, role: ROLE_NAME[rsel.value] })); });
        chips.appendChild(b);
      });
    }
    var cand = null, chosen = null;                // cand: eindeutiger Vorschlag; chosen: per Pfeiltaste gewaehlt
    function invite(h) {
      inp.value = ''; hideHits(); cand = chosen = null; drawInv(); drawChips();
      put(h.type, h.target, rsel.value, T('✓ Geteilt mit {name} ({role})', { name: h.name, role: ROLE_NAME[rsel.value] })); inp.focus();
    }
    function drawInv() {
      var h = chosen || cand;
      inv.disabled = !h || inp.disabled;
      inv.title = h ? T('{name} als {role} einladen', { name: h.name, role: ROLE_NAME[rsel.value] }) : T('Erst eine Person oder Gruppe wählen');
    }
    function hitList(d) {
      last = d; hits.textContent = ''; var any = false, tk = taken(), all = [], q = inp.value.trim().toLowerCase();
      cand = chosen = null;
      function add(type, target, name, sub, url) {
        any = true;
        var h = { type: type, target: target, name: name }; all.push(h);
        var b = el('button', 'sh-hit'); b.type = 'button'; b.setAttribute('role', 'option');
        b.appendChild(avatar(type, name, url));
        var tx = el('span', 'sh-who'); tx.appendChild(el('span', 'sh-name', name)); tx.appendChild(el('small', 'sh-sub', sub)); b.appendChild(tx);
        b.appendChild(el('span', 'sh-has', tk[type + ':' + target] ? T('hat Zugriff') : T('als {role} hinzufügen', { role: ROLE_NAME[rsel.value] })));
        b.addEventListener('click', function () { invite(h); });
        b.addEventListener('focus', function () { chosen = h; drawInv(); });
        hits.appendChild(b);
      }
      (d.users || []).forEach(function (u) { add('user', u.username, u.name, T('Person auf diesem Server') + (u.sub ? ' · ' + u.sub : ''), u.avatar); });   // sub: Merkmal fuer Gleichnamige (2.4)
      (d.groups || []).forEach(function (g) { add('group', g.name, g.name, T('Gruppe')); });
      (d.remote || []).forEach(function (h) {             // andere Saga-Instanz: Adressbuch (2.3) bzw. genaue Adresse name@server
        if (h.label) add(h.type, h.target, h.label, h.pub ? T('Person auf {host} · {addr}', { host: h.host, addr: h.target.replace(/^@/, '') })
                                                          : T('Person auf {host}', { host: h.host }), h.avatar);   // ohne oeffentlichen Namen: pseudonymer Handle (2.3)
        else add(h.type, h.target, h.name, h.type === 'remote' ? T('Andere Saga-Instanz') : T('Gruppe auf einer anderen Saga-Instanz'));
      });
      hits.hidden = !any; inp.setAttribute('aria-expanded', any ? 'true' : 'false');
      if (!any && inp.value.trim().length >= 3) setErr(d.remote_hint || T('Niemand gefunden.'));   // name@server: Grund vom Server
      var exact = all.filter(function (h) { return String(h.name || '').toLowerCase() === q || String(h.target || '').toLowerCase().replace(/^@/, '') === q.replace(/^@/, ''); });
      cand = all.length === 1 ? all[0] : exact.length === 1 ? exact[0] : null;
      drawInv();
    }
    function search() {
      var q = inp.value.trim(); setErr(''); lenHint(q); pubStatus(msg, ''); clearTimeout(tmr); drawChips();
      cand = chosen = null; drawInv();
      if (!q) { hideHits(); return; }
      var my = ++seq;
      tmr = setTimeout(function () {
        api('GET', '/api/share/targets?q=' + encodeURIComponent(q)).then(function (d) { if (my === seq && inp.value.trim()) hitList(d); })
          .catch(function (err) { setErr(err.message); });
      }, 200);
    }
    inp.addEventListener('input', search);
    inp.addEventListener('keydown', function (e) {
      var items = [].slice.call(hits.querySelectorAll('.sh-hit'));
      if (e.key === 'Escape' && !hits.hidden) { e.preventDefault(); e.stopPropagation(); hideHits(); return; }   // Esc: erst die Liste
      if (e.key === 'ArrowDown' && items.length) { e.preventDefault(); items[0].focus(); }
      if (e.key === 'Enter' && items.length) { e.preventDefault(); items[0].click(); }
    });
    hits.addEventListener('keydown', function (e) {
      var items = [].slice.call(hits.querySelectorAll('.sh-hit')), i = items.indexOf(document.activeElement);
      if (e.key === 'ArrowDown') { e.preventDefault(); (items[i + 1] || items[i]).focus(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); if (i <= 0) inp.focus(); else items[i - 1].focus(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); hideHits(); inp.focus(); }
    });
    inv.addEventListener('click', function () { var h = chosen || cand; if (h) invite(h); });
    inp.addEventListener('focus', function () { if (chosen) { chosen = null; drawInv(); } });
    rsel.addEventListener('change', drawInv);
    inp.disabled = rsel.disabled = !st.enabled || !st.shareable;
    drawHelp(); draw(); drawChips(); drawInv();
    setTimeout(function () { if (!inp.disabled) inp.focus(); }, 0);
    inp.addEventListener('click', function () { if (hits.hidden && last && inp.value.trim()) hitList(last); });
  }
  document.addEventListener('keydown', function (e) {
    if (!lockBlocked(e)) return;
    var nav = /^(Arrow|Page|Home|End|Escape|Shift|Control|Alt|Meta|Tab$)/.test(e.key) || ((e.metaKey || e.ctrlKey) && /^[acfkpl\[\]]$/i.test(e.key));
    if (nav) return;
    e.preventDefault(); e.stopPropagation(); lockHint();
  }, true);
  ['beforeinput', 'paste', 'drop', 'cut'].forEach(function (ev) {
    document.addEventListener(ev, function (e) { if (lockBlocked(e)) { e.preventDefault(); e.stopPropagation(); lockHint(); } }, true);
  });
  document.addEventListener('click', function (e) {               // Haekchen in Checklisten nicht umschalten
    if (lockBlocked(e) && e.target.closest('.cdx-list__checkbox, .cdx-list__checkbox-check, .pm-check, .pm-emo, .pm-qal')) { e.preventDefault(); e.stopPropagation(); lockHint(); }
  }, true);

  function showArchive() {
    var arch = (S.all || []).filter(function (p) { return p.archived && !(p.parent_id && (anyById(p.parent_id) || {}).archived); });
    openModal('📦 ' + T('Archiv'), function (body) {
      if (!arch.length) { body.appendChild(el('p', 'trash-hint', T('Nichts archiviert. Archivieren geht im Seitenmenü „⋯“ – die Seite verschwindet dann aus Baum und Suche, bleibt aber erhalten.'))); return; }
      body.appendChild(el('p', 'trash-hint', T('Archivierte Seiten fehlen im Seitenbaum und in der Suche. Links darauf funktionieren weiter.')));
      var ul = el('ul', 'trash-list');
      arch.forEach(function (p) {
        var li = el('li'), o = el('button', 'linkbtn', (ti(p.icon) || '📄') + ' ' + label(p)); o.type = 'button';
        o.addEventListener('click', function () { closeModal(); openPage(p.id); });
        var rb = el('button', 'linkbtn', T('Zurückholen')); rb.type = 'button';
        rb.addEventListener('click', function () { closeModal(); setArchived(p.id, false); });
        li.appendChild(o); li.appendChild(rb); ul.appendChild(li);
      });
      body.appendChild(ul);
    });
  }
  $('pg-archive-btn').addEventListener('click', showArchive);

  // --- Zuletzt geoeffnet, Links, Befehle (Befehlspalette + static/keys.js) --------------------
  function recents() { try { return (JSON.parse(HK.store('hk-pg-recent') || '[]') || []).filter(function (x) { return typeof x === 'number'; }); } catch (e) { return []; } }
  function rememberRecent(id) {
    if (EMBED) return;
    var r = recents().filter(function (x) { return x !== id; }); r.unshift(id); HK.store('hk-pg-recent', JSON.stringify(r.slice(0, 20)));
    renderRecent();
  }
  function pageLink(id, block) { return location.origin + '/notes#' + id + (block ? ':' + encodeURIComponent(block) : ''); }
  function copyLink(block) {
    if (!S.cur) return;
    var u = pageLink(S.cur.id, block);
    var done = function () { HK.toast(block ? T('Link zum Block kopiert') : T('Link kopiert')); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(u).then(done, function () { prompt(T('Link kopieren:'), u); });
    else prompt(T('Link kopieren:'), u);
  }
  function showBlock(bid) {
    var b = null;
    try { b = document.querySelector('#pg-editor .ce-block[data-id="' + CSS.escape(bid) + '"]'); } catch (e) { b = null; }
    if (!b) return false;
    b.scrollIntoView({ block: 'center', behavior: HK.smooth() });
    b.classList.remove('hk-flash'); void b.offsetWidth; b.classList.add('hk-flash');
    setTimeout(function () { b.classList.remove('hk-flash'); }, 2200);
    return true;
  }
  function goParent() { if (S.cur && S.cur.parent_id && byId(S.cur.parent_id)) openPage(S.cur.parent_id); }
  function actions() {
    var c = S.cur, a = [];
    function add(t, ic, fn, o) { o = o || {}; a.push({ t: t, ic: ic, fn: fn, kw: o.kw, kbd: o.kbd }); }
    var mk = isMac ? '⌘' : T('Strg') + '+';
    add(T('Neue Seite'), '＋', function () { newPage(null); }, { kw: 'new page anlegen erstellen' });
    var own = isOwner(), ed = canEdit();
    if (c) {
      if (ed && remCap(c, 'subpages')) add(T('Neue Unterseite'), '＋', function () { newPage(c.id); }, { kw: 'subpage unterseite anlegen' });
      add(T('Link zur Seite kopieren'), '🔗', function () { copyLink(); }, { kw: 'url teilen copy link', kbd: mk + 'L' });
      if (own) add(T('Teilen …'), 'grp', openShare, { kw: 'share teilen freigeben personen gruppen' });
      add(T('Kommentare'), '💬', function () { if (window.HKComments) HKComments.openAll(); }, { kw: 'comments kommentar unterhaltung' });
      if (own) add(c.pinned ? T('Von Favoriten lösen') : T('Zu Favoriten'), '★', function () { setPinned(!c.pinned); }, { kw: 'favorit stern pin' });
      if (ed && remCap(c, 'db')) add(c.wide ? T('Volle Breite aus') : T('Volle Breite ein'), '↔', function () { setWide(!c.wide); }, { kw: 'breite wide layout' });
      add(T('Vollbild'), '⤢', function () { setFull(!$('pages').classList.contains('pg-full')); }, { kw: 'fullscreen fokus' });
      if (own) add(T('Seite duplizieren'), '⧉', duplicatePage, { kw: 'kopie duplicate' });
      if (ed && remCap(c, 'versions')) add(T('Versionsverlauf'), '🕘', openVersions, { kw: 'history versionen' });
      if (remCap(c, 'export')) add(T('Als Markdown exportieren'), '⬇', function () { exportPage(false); }, { kw: 'export md download' });
      if (c.parent_id) add(T('Übergeordnete Seite'), '↑', goParent, { kw: 'eltern parent hoch', kbd: mk + '⇧U' });
      if (window.HKKeys) add(T('Inhaltsverzeichnis ein/aus'), '☰', HKKeys.toggleToc, { kw: 'toc gliederung ueberschriften' });
      if (window.HKGraph && !remoteId(c.id)) add(T('Lokaler Graph'), '✳', HKGraph.openLocal, { kw: 'graph local nachbarn verbindungen links' });
    }
    if (window.HKGraph && !EMBED) add(T('Graph'), '✳', function () { HKGraph.open({ mode: 'all', id: c && !remoteId(c.id) ? c.id : null }); }, { kw: 'graph netz verbindungen links obsidian' });
    if (!EMBED && $('pg-mem-btn')) add(T('Gedächtnis'), '◎', function () { location.href = '/gedaechtnis'; }, { kw: 'memory gedaechtnis erinnerungen 3d raum' });   // 3771: auch am Handy (Tab „Suchen“)
    if (!EMBED) {
      add(T('Zurück'), '←', function () { history.back(); }, { kw: 'back', kbd: mk + '[' });
      add(T('Vor'), '→', function () { history.forward(); }, { kw: 'forward', kbd: mk + ']' });
      add(T('Seitenleiste ein/aus'), '◧', function () { setSide(document.body.classList.contains('side-hidden')); }, { kw: 'sidebar', kbd: mk + '\\' });
    }
    if (c && own) add(c.locked ? T('Seite entsperren') : T('Seite sperren'), '🔒', function () { setLocked(!c.locked); }, { kw: 'lock sperren schuetzen' });
    if (c && own) add(c.archived ? T('Aus dem Archiv holen') : T('Seite archivieren'), '📦', function () { setArchived(c.id, !c.archived); }, { kw: 'archiv archive' });
    add(T('Archiv anzeigen'), '📦', showArchive, { kw: 'archiv archive' });
    add(T('Papierkorb'), '🗑', showTrash, { kw: 'trash geloescht' });
    if (S.gal !== false && !EMBED) add(T('Vorlagengalerie'), '🖼', function () { openGallery(null); },   // Fix27 #16: wie "+ Neue Seite" (Oberste Ebene vorgewaehlt)
                                       { kw: 'gallery vorlagen templates galerie vorlage' });
    if (window.HKSettings) add(T('Einstellungen'), '⚙', function () { HKSettings.open(); }, { kw: 'settings kalender immich nextcloud schluessel' });
    if (window.HKShortcuts) add(T('Tastenkürzel'), '⌨', function () { HKShortcuts.open(); }, { kw: 'shortcuts tastatur kuerzel hotkeys keyboard hilfe', kbd: mk + '/' });
    add(T('Heute'), '⌂', function () { HK.go('/dashboard'); }, { kw: 'home dashboard start today übersicht' });   // fix27 E2: "/" oeffnet ggf. die eigene Startseite
    return a;
  }

  // --- Live (1.4): jemand anderes hat die offene Seite geaendert (static/live.js meldet es) ------------------
  // Ohne ungespeicherte Aenderungen: still neu laden (Scroll-Position und Schreibmarke so gut es geht behalten).
  // Sonst (oder waehrend einer Eingabe ausserhalb des Editors, Peek, offener Schublade): Hinweis mit "Neu laden".
  // Der vorhandene Konfliktweg (409 beim Speichern) bleibt die Absicherung.
  function busy() { return !!(S.dirtyBody || S.dirtyTitle || S.conflict || S.lost || S.checking || S.loading || S.inflight); }
  function remoteChange(ev) {
    if (!EMBED && PK.id && ev && ev.id === PK.id) peekRemote(ev);    // Eintrag im Peek: der Rahmen hat keinen eigenen Kanal
    if (!S.cur || !ev || ev.id !== S.cur.id) return;
    if (!ev.gone && S.cur.kind === 'database') return;            // Datenbank: die Ansicht laedt selbst neu (hk-note-changed)
    if (ev.gone) { if (busy() && foreign()) lostAccess(404); else if (!busy()) openPage(ev.id); return; }
    var newer = ev.rev != null && S.cur.rev != null ? ev.rev > S.cur.rev : false;
    if (!newer && !(ev.updated && S.cur.updated && ev.updated > S.cur.updated + 0.001)) return;
    if (S.conflict) return;                                         // Konflikt-Hinweis steht schon
    // 2.5: nur Eigenschaften/Symbol geaendert (Server: meta, rev gleich) - Text und Titel sind unberuehrt, also kein
    // "Neu laden": Eigenschaften still nachziehen
    if (ev.meta && !newer) { metaRefresh(); return; }
    // T5 live: der Inhalt (auch eigene Aenderungen anderer Tabs und das Materialisieren des Raums, das als Ereignis
    // mit dem eigenen Namen auch an diesen Tab geht) kommt ueber Yjs - hier nur rev/Titel nachziehen, nie "Neu laden"
    if (liveBody() && !S.lost && !S.loading) {
      S.remoteAfter = Math.max(S.remoteAfter || 0, ev.rev || ((S.cur.rev || 0) + 1));
      if (S.dirtyTitle) { clearTimeout(S.timer); save(); return; }
      if (S.inflight || S.checking) return;
      liveApply(ev.by); return;
    }
    var a = document.activeElement, inEditor = a && $('pg-editor').contains(a) && a.isContentEditable;
    var typingElsewhere = a && $('page').contains(a) && !inEditor && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName);
    if (typingElsewhere || PK.id || document.body.classList.contains('side-open') || !$('pg-modal').hidden) { remoteHint(ev.by); return; }
    // Bug 2155: fremder Stand wird gerade eingearbeitet (Editor.js) - danach nachholen (applyDoc), kein "Neu laden"
    if (mergeable() && !S.lost && S.applying && !TIPTAP) { S.remoteAfter = Math.max(S.remoteAfter || 0, ev.rev || ((S.cur.rev || 0) + 1)); return; }
    if (mergeable() && !S.lost && !S.loading) {
      // 2.5 (P3 Stufe 1): kein "Neu laden" mehr - ungespeichert: gleich speichern (der Server fuehrt zusammen, die
      // Antwort bringt die fremden Bloecke mit); sonst nur die geaenderten Bloecke uebernehmen (Schreibmarke bleibt)
      S.remoteAfter = Math.max(S.remoteAfter || 0, ev.rev || ((S.cur.rev || 0) + 1));
      if (S.dirtyBody || S.dirtyTitle) { clearTimeout(S.timer); save(); return; }
      if (S.inflight || S.checking) return;              // die laufende Antwort bzw. danach liveApply
      liveApply(ev.by); return;
    }
    if (busy()) { remoteHint(ev.by); return; }
    silentReload(ev.by);
  }
  // Eigenschaften (und Symbol) der offenen Seite neu holen, ohne den Editor anzufassen; Eingabe in den Eigenschaften
  // geht vor (deren Speichern bringt den Stand ohnehin mit)
  function metaRefresh() {
    var id = S.cur && S.cur.id; if (!id) return;
    var a = document.activeElement; if (a && $('pg-props').contains(a)) return;
    api('GET', '/api/notes/' + id).then(function (n) {
      if (!S.cur || S.cur.id !== id || S.loading) return;
      S.cur.props = n.props; S.cur.updated = n.updated; S.cur.icon = n.icon;
      // Titelbild, Breite und Schrift kommen ebenfalls als meta-Ereignis (ohne Inhalt/Titel) - still nachziehen
      var moving = $('pg-cover') && $('pg-cover').classList.contains('moving');
      if (!moving && ((n.cover || '') !== (S.cur.cover || '') || n.cover_pos !== S.cur.cover_pos)) {
        S.cur.cover = n.cover || ''; S.cur.cover_pos = n.cover_pos; showCover();
      }
      if (!!n.wide !== !!S.cur.wide) { S.cur.wide = !!n.wide; $('page').classList.toggle('wide', S.cur.wide); }
      if (fontKnown(n)) { S.cur.font = n.font || null; S.cur.small = !!n.small; applyFont(S.cur); }
      // Sperre (anderes Geraet/Tab, ebenfalls ein meta-Ereignis): Schloss und Schreibschutz still nachziehen
      if (!!n.locked !== !!S.cur.locked) {
        S.cur.locked = !!n.locked; var lp = byId(id); if (lp) lp.locked = S.cur.locked; applyLock();
        if (!S.cur.locked && (S.dirtyTitle || S.dirtyBody)) save();
      }
      var p = byId(id); if (p && p.icon !== n.icon) { p.icon = n.icon; renderTree(); renderCrumbs(); }
      var b = document.activeElement; if (!(b && $('pg-props').contains(b))) applyKind();
    }).catch(function () { /* naechstes Ereignis bzw. Oeffnen holt es nach */ });
  }
  // Darf diese Seite zusammengefuehrt werden? (Block-Seite, bearbeitbar; Seite eines anderen Servers nur, wenn er merge1
  // kann - sonst bleibt es dort beim 409-Weg mit Konfliktleiste)
  function mergeable() { var c = S.cur; return !!c && c.format === 'blocks' && c.kind !== 'database' && (!remoteId(c.id) || remCap(c, 'merge1')) && !readOnly(); }
  // Antwort eines zusammengefuehrten Speicherns: unveraendert seit dem Senden -> zusammengefuehrten Stand zeigen; sonst die
  // eigenen neuen Eingaben behalten und beim naechsten Speichern mit Basis "eingereichte Fassung" nachreichen
  function mergedReply(id, d, sentStr, sentTitle) {
    var m = d.merged || {};
    if (m.conflicts && m.conflicts.length) HK.toast(T('Gleichzeitig geändert – beide Fassungen stehen untereinander.'));
    else if (m.lost && m.lost.length) HK.toast(T('Gleichzeitig geändert – die andere Fassung liegt in den Versionen.'));
    if (typeof d.title === 'string' && sentTitle !== null && !S.dirtyTitle && document.activeElement !== $('pg-title')) $('pg-title').value = d.title;
    if (TIPTAP) {
      if (typeof d.body !== 'string' || !S.editor || sentStr === null) {
        if (typeof d.body === 'string' && S.editor && !S.dirtyBody) applyBody(id, d.body);
        return null;
      }
      S.editor.save().then(function (now) {
        if (!S.cur || S.cur.id !== id) return;
        if (now && JSON.stringify(now.blocks) === sentStr && !S.dirtyBody) return applyBody(id, d.body);
        S.baseSent = { id: id, rev: d.rev }; S.dirtyBody = true; schedule();       // weitergeschrieben: Rebase beim naechsten Speichern
      });
      return null;
    }
    if (typeof d.body !== 'string' || !S.editor) return null;
    // Editor.js (Bug 2155): den zusammengefuehrten Stand blockweise einarbeiten - auch waehrend weitergeschrieben wird;
    // seit dem Senden bearbeitete Bloecke bleiben (Basis: die eingereichte Fassung, als bases beim naechsten Speichern)
    if (sentStr === null) {                          // nur der Titel ging mit: der Inhalt im Editor beruht auf merged.from
      return applyBody(id, d.body, { mode: 'live', baseRev: m.from }).then(function (r) { if (r === 'local') rebaseLater(id, m.from, d.rev); });
    }
    return applyBody(id, d.body, { base: sentStr, mode: 'merged', baseRev: d.rev }).then(function (r) {
      if (r === 'keep') { S.baseSent = { id: id, rev: d.rev }; S.lastBlocks = null; S.dirtyBody = true; schedule(); }   // lokal verschoben: Server fuehrt zusammen
    });
  }
  function applyBody(id, body, opt) {
    var doc; try { doc = JSON.parse(body); } catch (e) { return Promise.resolve(); }
    if (!doc || !Array.isArray(doc.blocks)) return Promise.resolve();
    return applyDoc(id, doc, opt);
  }
  // Bug 2155: beim Einarbeiten eine ungespeicherte lokale Aenderung gefunden -> nichts uebernommen. Basis bleibt die alte
  // rev; gleich mit merge speichern - der Server fuehrt zusammen, die Antwort bringt die fremden Bloecke
  function rebaseLater(id, oldRev, newRev) {
    if (!S.cur || S.cur.id !== id) return;
    if (oldRev != null && S.cur.rev === newRev) S.cur.rev = oldRev;
    S.remoteAfter = Math.max(S.remoteAfter || 0, newRev || 0);
    S.lastBlocks = null; S.dirtyBody = true; clearTimeout(S.timer); save();
  }
  // Fremden Stand einer Seite holen und blockweise uebernehmen (statt die ganze Seite neu zu laden)
  function liveApply(by) {
    var id = S.cur && S.cur.id; if (!id) return Promise.resolve();
    S.remoteAfter = 0;
    // 2.5 (docs/APP-API.md "Rebase" 5): nur die seit der eigenen rev geaenderten Bloecke holen (?since) - unveraenderte
    // kommen als {id} und werden aus dem Editor ergaenzt; fehlt delta (Basis weg, aeltere Server): voller body
    var since = S.cur.rev;
    return api('GET', '/api/notes/' + id + (since != null ? '?since=' + encodeURIComponent(since) : '')).then(function (n) {
      if (!S.cur || S.cur.id !== id || n.format !== 'blocks' || S.loading) return;
      if (S.dirtyBody || S.dirtyTitle || S.inflight) { S.remoteAfter = n.rev; if (S.dirtyBody || S.dirtyTitle) save(); return; }
      if (n.delta && typeof n.body !== 'string') {
        return deltaBody(id, n.delta, since).then(function (body) {
          if (body === null) return api('GET', '/api/notes/' + id).then(function (f) { return liveTake(id, f, by); });
          n.body = body; return liveTake(id, n, by);
        });
      }
      return liveTake(id, n, by);
    }).catch(function () { /* naechstes Ereignis bzw. Speichern holt es nach */ });
  }
  // delta {from, blocks} + eigener Stand (Editor, unveraendert seit from) -> body; null = nicht vollstaendig (voll laden)
  function deltaBody(id, delta, since) {
    if (!S.editor || delta.from !== since || !Array.isArray(delta.blocks)) return Promise.resolve(null);
    return S.editor.save().then(function (cur) {
      if (!S.cur || S.cur.id !== id || S.dirtyBody || S.cur.rev !== since) return null;
      var mine = {}; (cur.blocks || []).forEach(function (b) { if (b.id) mine[b.id] = b; });
      var out = [];
      for (var i = 0; i < delta.blocks.length; i++) {
        var b = delta.blocks[i];
        if (!b || !b.id) return null;
        if (b.type) out.push(b);
        else if (mine[b.id]) out.push(mine[b.id]);
        else return null;
      }
      S.deltaUsed = (S.deltaUsed || 0) + 1;            // fuer Tests (tests/merge_web.js)
      return JSON.stringify({ blocks: out });
    }, function () { return null; });
  }
  function liveTake(id, n, by) {
    if (!S.cur || S.cur.id !== id || n.format !== 'blocks' || S.loading || typeof n.body !== 'string') return;
    if (S.dirtyBody || S.dirtyTitle || S.inflight) { S.remoteAfter = n.rev; if (S.dirtyBody || S.dirtyTitle) save(); return; }
    var old = S.cur.rev;
    S.cur.rev = n.rev; S.cur.updated = n.updated; S.cur.updated_by = n.updated_by;
    if (window.HKMention) HKMention.setPeople(n.people);
    if (n.title !== S.cur.title && document.activeElement !== $('pg-title')) { S.cur.title = n.title; $('pg-title').value = n.title || ''; var p = byId(id); if (p) p.title = n.title; renderTree(); renderCrumbs(); setLocation(); }
    return applyBody(id, n.body, { mode: 'live', baseRev: old }).then(function (r) {
      if (r === 'local') { rebaseLater(id, old, n.rev); return; }           // inzwischen getippt (Bug 2155)
      if (by && by.name && !liveBody()) state(T('Aktualisiert – geändert von {name}', { name: by.name }), 'ok');   // live (E9): still
    });
  }
  // Vergleichsschluessel eines Blocks - Schluessel sortiert, leere tunes wie keine (Editor.js schreibt "tunes": {} auch in
  // verschachtelte Bloecke, der Server laesst es weg und fuehrt Felder in anderer Reihenfolge zusammen; sonst galt ein
  // unveraenderter Block als geaendert und wurde ersetzt - Spalten samt Fokus darin, Bug 2155)
  function canonJ(x) {
    if (Array.isArray(x)) return x.map(canonJ);
    if (!x || typeof x !== 'object') return x;
    var o = {};
    Object.keys(x).sort().forEach(function (k) {
      if (x[k] === undefined) return;                  // wie JSON: fehlt
      var v = canonJ(x[k]);
      if (k === 'tunes' && v && typeof v === 'object' && !Array.isArray(v) && !Object.keys(v).length) return;
      o[k] = v;
    });
    return o;
  }
  function blkSig(b) { return JSON.stringify(canonJ({ type: b.type, data: b.data, tunes: b.tunes })); }
  function typedSince(bid, seq) { return ((S.inAt && S.inAt[bid]) || 0) > seq; }
  function jclone(x) { return x === undefined ? undefined : JSON.parse(JSON.stringify(x)); }
  // Bug 2155: Plan fuer das Einarbeiten eines fremden Stands (oberste Ebene) in den offenen Editor.js-Editor.
  // mine = Editor jetzt, theirs = fremder Stand, baseStr = Stand, auf dem mine beruht (eingereichte Fassung bzw. zuletzt
  // gespeichert/uebernommen, JSON der Bloecke; null = unbekannt). Lokal geaendert = anders als die Basis (auch neu bzw.
  // geloescht) oder seit dem Lesen getippt - solche Bloecke bleiben wie im Editor, alle anderen wie im fremden Stand.
  // -> {want: Zielfolge, local: Anzahl, isLocal, localIds, moved: lokal umgestellt (dann nichts anfassen), mine, bad}
  function applyPlan(mine, theirs, baseStr, seq0) {
    var base = null; try { base = typeof baseStr === 'string' ? JSON.parse(baseStr) : null; } catch (e) { base = null; }
    if (!Array.isArray(base)) base = null;
    var mBy = Object.create(null), tBy = Object.create(null), bSig = null, local = Object.create(null), gone = Object.create(null), n = 0;
    var bad = theirs.some(function (x) { return !x || !x.id || !x.type; }) || mine.some(function (x) { return !x || !x.id; });
    mine.forEach(function (x) { if (x && x.id) mBy[x.id] = x; });
    theirs.forEach(function (x) { if (x && x.id) tBy[x.id] = x; });
    if (base) { bSig = Object.create(null); base.forEach(function (x) { if (x && x.id) bSig[x.id] = blkSig(x); }); }
    mine.forEach(function (x) {
      if (!x || !x.id) return;
      if ((bSig && bSig[x.id] !== blkSig(x)) || typedSince(x.id, seq0)) { local[x.id] = 1; n++; }
    });
    if (bSig) Object.keys(bSig).forEach(function (bid) { if (!mBy[bid]) { gone[bid] = 1; n++; } });
    var moved = false;
    if (n && base) {
      var bo = base.filter(function (x) { return x && mBy[x.id]; }).map(function (x) { return x.id; });
      var co = mine.filter(function (x) { return x && x.id && bSig[x.id] !== undefined; }).map(function (x) { return x.id; });
      moved = bo.join('\n') !== co.join('\n');
    }
    var order = [];
    theirs.forEach(function (x) { if (x && x.id && !gone[x.id] && order.indexOf(x.id) < 0) order.push(x.id); });
    mine.forEach(function (x, i) {                   // lokal neue bzw. fremd geloeschte, hier geaenderte: hinter ihren Vorgaenger
      if (!x || !x.id || !local[x.id] || order.indexOf(x.id) >= 0) return;
      var j = i - 1; while (j >= 0 && order.indexOf(mine[j].id) < 0) j--;
      order.splice(j < 0 ? 0 : order.indexOf(mine[j].id) + 1, 0, x.id);
    });
    return { want: order.map(function (bid) { return local[bid] ? mBy[bid] : tBy[bid]; }), local: n, isLocal: local,
             localIds: Object.keys(local), moved: moved, mine: mBy, bad: bad };
  }
  function topBlockEl(bid) {
    var red = $('pg-editor').querySelector('.codex-editor__redactor');
    if (!red) return null;
    for (var i = 0; i < red.children.length; i++) if (red.children[i].dataset && red.children[i].dataset.id === bid) return red.children[i];
    return null;
  }
  // Schreibmarke im n-ten Eingabefeld eines Blocks auf Zeichen off setzen (verschachtelte Editoren; sonst Editor.js caret)
  function setCaretIn(blk, ce, off) {
    var eds = blk.querySelectorAll('[contenteditable="true"]'), t = eds[ce] || eds[0]; if (!t) return;
    try { t.focus({ preventScroll: true }); } catch (e) { /* alt */ }
    var w = document.createTreeWalker(t, NodeFilter.SHOW_TEXT), nd, left = off || 0, r = document.createRange(), done = false;
    while ((nd = w.nextNode())) { if (left <= nd.length) { r.setStart(nd, left); done = true; break; } left -= nd.length; }
    if (!done) r.selectNodeContents(t);
    r.collapse(!done ? false : true);
    var s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
  }
  // Editor.js: Plan schrittweise ausfuehren (loeschen, einfuegen, verschieben, geaenderte Bloecke ersetzen) - ohne neu zu
  // zeichnen; Bloecke, in die waehrenddessen getippt wird, bleiben unangetastet (kept). Schreibmarke und Lage bleiben.
  function applySteps(ed, plan, seq0, kept) {
    var want = plan.want, ids = want.map(function (x) { return x.id; }), touched = false;
    var caret = caretBlock(), sc = document.scrollingElement || document.documentElement;
    var anchor = caret && topBlockEl(caret.id), top0 = anchor ? anchor.getBoundingClientRect().top : null;
    var text0 = anchor ? ceText(anchor, caret.ce) : null, caretUpd = false;
    function skip(bid) { if (typedSince(bid, seq0)) kept[bid] = 1; return !!kept[bid]; }
    function idAt(i) { var b = ed.blocks.getBlockByIndex(i); return b ? b.id : null; }
    function idx(bid) { for (var i = 0, n = ed.blocks.getBlocksCount(); i < n; i++) if (idAt(i) === bid) return i; return -1; }
    function inWant(bid) { return ids.indexOf(bid) >= 0; }
    function insert(x, at) {
      ed.blocks.insert(x.type, jclone(x.data), {}, at, false, false, x.id);
      if (x.tunes && Object.keys(x.tunes).length) return ed.blocks.update(x.id, jclone(x.data), jclone(x.tunes));
    }
    var chain = Promise.resolve();
    Object.keys(plan.mine).forEach(function (bid) {  // 1. fremd geloescht (hier unveraendert)
      if (inWant(bid)) return;
      chain = chain.then(function () { if (skip(bid)) return; var k = idx(bid); if (k >= 0) { ed.blocks.delete(k); touched = true; } });
    });
    want.forEach(function (x, wi) {                  // 2. Reihenfolge, neue und geaenderte Bloecke
      chain = chain.then(function () {
        var pos = wi ? idx(ids[wi - 1]) + 1 : 0, n = ed.blocks.getBlocksCount();
        while (pos < n && !inWant(idAt(pos))) pos++;   // stehen gebliebene (waehrenddessen bearbeitete) Bloecke ueberspringen
        var k = idx(x.id), had = plan.mine[x.id];
        if (k < 0) { touched = true; return insert(x, pos); }
        if (k !== pos) { ed.blocks.move(k < pos ? pos - 1 : pos, k); touched = true; }
        if (plan.isLocal[x.id] || !had || blkSig(had) === blkSig(x) || skip(x.id)) return;
        touched = true; if (caret && x.id === caret.id) caretUpd = true;
        if (had.type === x.type) return ed.blocks.update(x.id, jclone(x.data), jclone(x.tunes || {}));
        var at = idx(x.id); ed.blocks.delete(at); return insert(x, at);
      });
    });
    chain = chain.then(function () {                 // 3. leerer Ersatzblock (Editor.js nach dem Loeschen des letzten Blocks)
      for (var i = ed.blocks.getBlocksCount() - 1; i >= 0 && ed.blocks.getBlocksCount() > 1; i--) {
        var bid = idAt(i), b = ed.blocks.getBlockByIndex(i);
        if (inWant(bid) || plan.mine[bid] || skip(bid) || !b || (b.holder.textContent || '').trim()) continue;
        var sel = window.getSelection();
        if (sel && sel.rangeCount && b.holder.contains(sel.getRangeAt(0).startContainer)) continue;
        ed.blocks.delete(i);
      }
    });
    return chain.then(function () { return restore; });
    // Schreibmarke/Lage - erst, wenn auch neue verschachtelte Editoren fertig sind (die nehmen beim Start die Auswahl weg)
    function restore() {
      if (!caret) return;
      var el = topBlockEl(caret.id); if (!el) return;
      var sel = window.getSelection(), inside = !!(sel && sel.rangeCount && el.contains(sel.getRangeAt(0).startContainer));
      if (inside && (!touched || !caret.flat || !sel.isCollapsed)) { /* Schreibmarke steht noch: nichts anfassen */ }
      else {
        var now = inside ? caretBlock() : null, off = now && now.id === caret.id ? now.off : caret.off;
        if (caretUpd && !inside && text0 !== null) off = mapOffset(text0, ceText(el, caret.ce), caret.off);   // fremder Text im Block
        if (caret.flat) { try { ed.caret.setToBlock(idx(caret.id), 'default', off); } catch (e) { setCaretIn(el, caret.ce, off); } }
        else setCaretIn(el, caret.ce, off);
      }
      if (top0 !== null) { var dy = el.getBoundingClientRect().top - top0; if (Math.abs(dy) > 1) sc.scrollTop += dy; }   // Lage halten
    }
  }
  function ceText(blk, ce) { var eds = blk.querySelectorAll('[contenteditable="true"]'), t = eds[ce] || eds[0]; return t ? t.textContent : null; }
  // Schreibmarke (Abstand off in a) auf die neue Folge b abbilden. a/b: Text (Editor.js, UTF-16-Einheiten) oder Feld mit
  // einem Eintrag je Position (Tiptap, static/pm-editor.js mapInBlock). Aenderung davor verschiebt sie, Aenderung
  // dahinter nicht. Bugs-DB 2177: aendert sich der Block vor UND hinter ihr (ein Mittelstueck um die Marke), bleibt sie
  // zwischen den Zeichen, die links und rechts von ihr am laengsten gleich geblieben sind (Anker); ohne Anker (Text um
  // die Marke ersetzt/geloescht) wie bisher ans Ende der Aenderung. Nie zwischen die Haelften eines Ersatzzeichenpaars.
  // Bugs-DB 2180: ein Anker braucht mindestens ANCHOR_MIN gleiche Eintraege (links + rechts zusammen) - ein einzelnes
  // gleiches Zeichen ist bei ersetztem Text meist Zufall ("wo|rld" -> "there": nicht "the|re"); ein kuerzeres Mittelstueck
  // zaehlt nur, wenn es ganz erhalten ist (dann ist die Stelle eindeutig belegt)
  var ANCHOR_MIN = 3;
  function mapOffset(a, b, off) {
    var p = 0, n = Math.min(a.length, b.length);
    while (p < n && a[p] === b[p]) p++;
    if (p > 0 && p < a.length && surLo(a[p])) p--;
    var q = 0;
    while (q < n - p && a[a.length - 1 - q] === b[b.length - 1 - q]) q++;
    if (q > 0 && q < a.length - p && surLo(a[a.length - q])) q--;
    if (off <= p) return off;
    if (off >= a.length - q) return b.length - (a.length - off);
    var ea = a.length - q, eb = b.length - q, best = eb, sc = 0, W = 200;
    if (eb - p > 50000) return eb;
    for (var s = eb; s >= p; s--) {                   // von hinten: bei Gleichstand gewinnt die spaetere Stelle
      if (s < eb && s > p && surLo(b[s])) continue;
      var l = 0, r = 0;
      while (l < W && off - 1 - l >= p && s - 1 - l >= p && a[off - 1 - l] === b[s - 1 - l]) l++;
      while (r < W && off + r < ea && s + r < eb && a[off + r] === b[s + r]) r++;
      if (l + r > sc) { sc = l + r; best = s; }
    }
    return sc >= Math.min(ANCHOR_MIN, ea - p) ? best : eb;
  }
  function surLo(x) { var c = typeof x === 'string' && x.length === 1 ? x.charCodeAt(0) : 0; return c >= 0xDC00 && c <= 0xDFFF; }
  // Editor.js, Rueckfall (Plan nicht schrittweise ausfuehrbar): neu zeichnen, Schreibmarke im selben Block wiederherstellen
  function renderKeep(ed, doc) {
    var sc = document.scrollingElement || document.documentElement, y = sc.scrollTop, caret = caretBlock();
    return ed.render(doc).then(function () {
      sc.scrollTop = y;
      if (caret) { var i = ed.blocks.getBlockIndex(caret.id); if (i >= 0) try { ed.caret.setToBlock(i, 'default', caret.off); sc.scrollTop = y; } catch (e) { /* weg */ } }
    });
  }
  // Dokument in den offenen Editor bringen. Tiptap: blockweise in einer Transaktion. Editor.js (Bug 2155): schrittweise
  // (applyPlan/applySteps), ungespeicherte eigene Bloecke bleiben. opt: base (JSON der Bloecke, auf denen der Editor
  // beruht; Standard S.lastBlocks), mode 'live' (lokale Aenderung -> nichts anfassen, 'local') bzw. 'merged' (lokale
  // Bloecke behalten, Basis baseRev als bases), baseRev. -> Promise: 'ok' | 'kept' | 'local' | 'keep' | 'gone' | 'err'
  function applyDoc(id, doc, opt) {
    var ed = S.editor; if (!ed || !S.cur || S.cur.id !== id) return Promise.resolve();
    if (TIPTAP) {                                     // blockweise in einer Transaktion (ohne Undo-Schritt, Schreibmarke bleibt)
      S.applying = true; S.loading = true;
      return Promise.resolve().then(function () { ed.applyBlocks(doc.blocks); return ed.save(); }).then(function (o) {
        S.lastBlocks = JSON.stringify(o.blocks);
        document.dispatchEvent(new CustomEvent('hk-page-ready', { detail: { id: id } }));
      }).catch(function () { /* naechstes Speichern gleicht ab */ }).then(function () {
        S.loading = false; S.applying = false;
        if (S.typed) { S.typed = false; S.dirtyBody = true; schedule(); }
      });
    }
    var o = opt || {}, seq0 = S.inSeq || 0, kept = Object.create(null), plan = null;
    S.applying = true;
    var p = ed.save().then(function (cur) {
      if (!S.cur || S.cur.id !== id) return 'gone';
      plan = applyPlan(cur.blocks || [], doc.blocks, o.base === undefined ? S.lastBlocks : o.base, seq0);
      if (plan.local && o.mode === 'live') return 'local';
      if (plan.moved) return 'keep';
      S.loading = true;
      var run = plan.bad ? renderKeep(ed, plan.local ? { blocks: plan.want } : doc)
        : applySteps(ed, plan, seq0, kept).catch(function () { return renderKeep(ed, { blocks: plan.want }); });
      var fin = null;
      return run.then(function (f) {
        fin = typeof f === 'function' ? f : null;
        return Promise.race([Promise.all((S.eds || []).filter(function (x) { return x.holder.isConnected; }).map(function (x) { return x.ed.isReady; })),
                             new Promise(function (r) { setTimeout(r, 3000); })]);
      }).then(function () { if (fin) fin(); return ed.save(); }).then(function (out) {
        var kn = plan.local || Object.keys(kept).length;
        S.lastBlocks = kn ? null : JSON.stringify(out.blocks); decorateLinks();
        document.dispatchEvent(new CustomEvent('hk-page-ready', { detail: { id: id } }));
        return kn ? 'kept' : 'ok';
      });
    }).catch(function () { return 'err'; /* Editor beschaeftigt: naechstes Speichern gleicht ab */ }).then(function (r) {
      S.loading = false; S.applying = false;
      if (S.applyP === p) S.applyP = null;
      if (r === 'kept' && S.cur && S.cur.id === id) {
        // behaltene Bloecke beruhen auf der Basis (eingereichte Fassung zu baseRev) - beim naechsten Speichern als bases
        var bm = {};                                   // (Server nimmt nur IDs, die es in jener Fassung gab)
        plan.localIds.concat(Object.keys(kept)).forEach(function (bid) { if (o.baseRev != null && plan.mine[bid]) bm[bid] = o.baseRev; });
        var prev = S.pendBases && S.pendBases.id === id ? S.pendBases.m : {};
        Object.keys(prev).forEach(function (bid) { bm[bid] = prev[bid]; });    // aeltere Basis eines noch nicht gesendeten Blocks gilt
        S.pendBases = Object.keys(bm).length ? { id: id, m: bm } : null;
        S.dirtyBody = true; schedule();
      }
      // waehrenddessen getippt: steckt schon im eben gelesenen Vergleichsstand (S.lastBlocks), ist aber nicht gespeichert -
      // sonst hielte save() es fuer "unveraendert" und liesse es fallen (wie beim Laden, openPage; Pruefung 2155)
      if (S.typed) { S.typed = false; S.lastBlocks = null; S.dirtyBody = true; schedule(); }
      if (r !== 'local' && r !== 'keep' && S.remoteAfter && S.cur && S.cur.id === id && S.remoteAfter > (S.cur.rev || 0)) {
        if (S.dirtyBody || S.dirtyTitle) { clearTimeout(S.timer); save(); }       // waehrenddessen gemeldete fremde Aenderung
        else if (!S.inflight) setTimeout(function () { liveApply(null); }, 0);
      }
      return r;
    });
    S.applyP = p;
    return p;
  }
  // Block (oberste Ebene) mit der Schreibmarke + Abstand darin
  function caretBlock() {
    var pos = caretPos(); if (!pos) return null;
    var red = $('pg-editor').querySelector('.codex-editor__redactor'), blk = red && red.children[pos.idx];
    return blk && blk.dataset.id ? { id: blk.dataset.id, off: pos.off, flat: pos.flat, ce: pos.ce } : null;
  }
  function remoteHint(by) {
    var bar = $('pg-remote');
    if (!bar) { bar = el('div', 'pg-conflict pg-remote'); bar.id = 'pg-remote'; bar.setAttribute('role', 'status'); topNote(bar); }
    bar.textContent = '';
    bar.appendChild(el('span', 'pgc-t', by && by.name ? T('{name} hat diese Seite geändert', { name: by.name }) : T('Diese Seite wurde an anderer Stelle geändert')));
    var go = el('button', 'btn btn-primary', T('Neu laden')); go.type = 'button';
    go.addEventListener('click', function () {
      var id = S.cur && S.cur.id, draft = (S.dirtyBody || S.dirtyTitle) ? draftText() : '';
      clearRemote(); if (!id) return;
      clearTimeout(S.timer); S.dirtyBody = S.dirtyTitle = false; clearConflict();
      openPage(id).then(function () {
        if (draft) showDraft(T('Dein Entwurf'), T('Die neue Version ist geladen. Dein nicht gespeicherter Text steht unten – kopiere, was du behalten willst.'), draft);
      });
    });
    var x = el('button', 'icon-btn pg-remote-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Hinweis schließen'));
    x.addEventListener('click', clearRemote);
    bar.appendChild(go); bar.appendChild(x);
  }
  function clearRemote() { var b = $('pg-remote'); if (b) b.remove(); }
  document.addEventListener('hk-page-open', clearRemote);
  // andere Seite geoeffnet: eine beim Sperren (423) abgelehnte Eingabe der vorigen Seite gehoert nicht zur neuen
  // (sonst ginge sie beim naechsten Speichern als Titel/Inhalt der neuen Seite mit)
  document.addEventListener('hk-page-open', function () { if (S.held) { S.held = null; S.dirtyBody = S.dirtyTitle = false; } });
  // Position der Schreibmarke: Index des obersten Blocks + Zeichen-Abstand im bearbeitbaren Teil
  function caretPos() {
    var sel = window.getSelection(), box = $('pg-editor');
    if (!sel || !sel.rangeCount || !box) return null;
    var r = sel.getRangeAt(0), node = r.startContainer, elx = node.nodeType === 1 ? node : node.parentElement;
    if (!elx || !box.contains(elx)) return null;
    var red = box.querySelector('.codex-editor__redactor'), blk = elx.closest('.ce-block');
    while (blk && blk.parentElement !== red) blk = blk.parentElement ? blk.parentElement.closest('.ce-block') : null;
    var ed = elx.closest('[contenteditable="true"]');
    if (!blk || !ed || !blk.contains(ed)) return null;
    var pre = document.createRange(); pre.selectNodeContents(ed); pre.setEnd(r.startContainer, r.startOffset);
    // flat: Eingabefeld gehoert direkt zum Block (nicht zu Spalten/Ausklappbar darin); ce: Nummer des Eingabefelds im Block
    return { idx: [].indexOf.call(red.children, blk), off: pre.toString().length, flat: ed.closest('.ce-block') === blk,
             ce: [].indexOf.call(blk.querySelectorAll('[contenteditable="true"]'), ed) };
  }
  function silentReload(by) {
    var sc = document.scrollingElement || document.documentElement, y = sc.scrollTop, pos = caretPos(), id = S.cur.id;
    return openPage(id).then(function () {
      if (!S.cur || S.cur.id !== id) return;
      sc.scrollTop = y;
      if (pos && S.editor) { try { S.editor.caret.setToBlock(pos.idx, 'default', pos.off); sc.scrollTop = y; } catch (e) { /* Block gibt es nicht mehr */ } }
      if (by && by.name) state(T('Aktualisiert – geändert von {name}', { name: by.name }), 'ok');
    });
  }

  // --- Start ----------------------------------------------------------------
  window.HKPages = {
    // Bausteine fuer static/keys.js (Tastenkuerzel, Block-Aktionen, Inhaltsverzeichnis)
    k: { cur: function () { return S.cur; }, editor: function () { return S.editor; },
         eds: function () { return (S.eds || []).filter(function (x) { return x.holder.isConnected; }); },
         open: function (id) { return openPage(id); }, mapOffset: mapOffset, byId: byId, goParent: goParent, copyLink: copyLink, showBlock: showBlock,
         readOnly: function () { return readOnly(); }, deltaUsed: function () { return S.deltaUsed || 0; },
         calcNum: calcNum,                                      // Widgets/Fusszeile (tests/seiten_widgets.js: gemeinsame Testvektoren)
         chartTicks: chartTicks,                                // 2.5 Paket 4: Achsen (tests/browser_widgets2.js, tests/chart_ticks.json)
         wgChartClean: wgChartClean, wgChartKeys: WG_CHART_KEYS,  // Bugs-DB 2361: = saga/dbcalc.clean_chart_spec (tests/browser_widget_slash_neu.js)
         onDocChange: onDocChange,                              // Editor-Fassade (static/editor-doc.js)
         // 2.5 (Tiptap T2, static/pm-editor.js): Farb-Slash, Verweis-Auswahl mit eigenem Einfuegen, Dienste
         slashColor: slashColor, services: function () { return S.services || []; },
         picker: function (rect, insert) { pick.range = null; pick.insert = insert; openPicker(rect); },
         // 2.5 (Tiptap T4b, static/pm-tools-daten.js): Werkzeugklassen fuer die Node-View-Bruecke - unveraendert wie in Editor.js
         tools: { DatabaseTool: DatabaseTool, TasksTool: TasksTool, CalendarTool: CalendarTool, WidgetTool: WidgetTool,
                  ButtonsTool: ButtonsTool, wgKinds: WG_KINDS, wgDefaults: wgDefaults, wgLoad: function () { return loadWidgets(); },
                  // 2.5 (Tiptap T4a, static/pm-tools-medien.js): Nextcloud/Einbetten ueber die Bruecke, Zwischenablage, Dateiverweise
                  NextcloudTool: NextcloudTool, EmbedTool: EmbedTool },
         media: { fixRefs: fixRefs, clipImage: clipImage, fileRef: FILE_REF, ytId: ytId, ncKey: ncKey,
                  // Nextcloud-Block einer anderen Person, der nicht schon in dieser Seite stand: nicht einfuegen/speichern (wie validate)
                  ncOk: function (d) { return !!(d && d.fileid) && !(d.author && S.ncMe && d.author !== S.ncMe && !(S.ncKeys || {})[ncKey(d)]); },
                  ncAdd: function (d) { S.ncKeys = S.ncKeys || {}; S.ncKeys[ncKey(d)] = true; S.ncStat = null; } },
         dup: function (ed, blk) { return dupBlock(ed, blk); }, styleAt: styleAt, styleBlock: styleBlock, colors: COLORS, colorNames: COLOR_NAMES,
         toggleOf: function (node) { var w = node && node.closest ? node.closest('.tgl') : null; return w ? TGL_OF.get(w) || null : null; },
         embed: EMBED, isMac: isMac, cleanClip: function (list, nested) { return cleanClip(list, nested ? nestedTools() : (S.tools || ttTools())); }, openQS: function () { openQS(); }, pages: function () { return S.pages; }, label: label, ti: ti,
         recents: recents, decorate: function () { decorateLinks(); }, ancestors: ancestors,
         // 2.5 (P6-1/P6-4, static/editor25.js): Mehrfachauswahl, Vorschaubilder, Verschieben
         uph: UPH, remoteId: remoteId, shared: function () { return S.shared || []; },
         dirty: function () { if (!S.loading) { S.dirtyBody = true; schedule(); } },
         nested: function (holder, blocks, ph) { return nestedEditor(holder, blocks, ph, true); },   // 2.5 (P6-6): Inhalt synchronisierter Bloecke
         kill: function (ed) { killEditor(ed); },
         save: function () { return save(); }, apply: function () { return liveApply(null); },
         liveBound: function () { return liveBody(); },          // pm-tools.js: Inhalt live gebunden (T5)
         recheck: function () { return recheck(true); },        // static/comments.js: Rolle/Zugriff nach 403/404 neu pruefen
         // pm-live.js: Server meldet "kein Zugriff mehr" (bye access) - sichtbar wie beim Speichern (Testlabor 2.11.:
         // vorher blieb der Text ohne Hinweis stehen); sofort schreibgeschuetzt
         lost: function (id) {
           if (!S.cur || S.cur.id !== id || !foreign() || S.lost) return;
           try { if (S.editor && S.editor.setEditable) S.editor.setEditable(false); } catch (x) { /* egal */ }
           $('pg-title').readOnly = true;
           lostAccess(404);
         },
         // pm-live.js (Bug 2123): Sperre ueber den Live-Kanal - on: gesperrt (held: abgelehnte Live-Eingabe ist vorgemerkt,
         // wie beim Titel nach 423: Schloss, Hinweis, Nachfrage beim Verlassen); !on: entsperrt (vorgemerkte Live-Eingabe
         // sendet pm-live selbst, ein vorgemerkter Titel geht hier mit)
         liveLock: function (id, on, held) {
           if (!S.cur || S.cur.id !== id) return;
           var lp = byId(id);
           if (on) {
             if (held) { S.held = id; S.dirtyBody = true; }          // dirtyBody: nur fuer beforeunload/schedule (live: kein PATCH)
             if (!S.cur.locked) { S.cur.locked = true; if (lp) lp.locked = true; applyLock(); }
             if (held) { state(T('Nicht gespeichert: {err}', { err: T('Seite ist gesperrt – erst entsperren') }), 'err'); lockHint(); }
             return;
           }
           if (S.cur.locked) { S.cur.locked = false; if (lp) lp.locked = false; applyLock(); }
           if (S.held === id && liveBody()) { S.dirtyBody = false; if (!S.dirtyTitle) { S.held = null; state('', 'quiet'); } }
           if (S.dirtyTitle || S.dirtyBody) save();
         },
         // Live-Kanal (static/live.js): Seitenliste neu laden, fremde Aenderung der offenen Seite, ungelesen-Punkt im Baum
         reloadList: function () { return loadList(); }, remote: remoteChange,
         focusBlock: function () {                              // 2.5 (P3): Block mit der Schreibmarke (fuer die Anwesenheit)
           if (TIPTAP) return S.editor && S.editor.focusBlock ? S.editor.focusBlock() : null;
           var a = document.activeElement, box = $('pg-editor'); if (!a || !box || !box.contains(a)) return null;
           var blk = a.closest('[data-block-id]'); return blk ? blk.getAttribute('data-block-id') : null;
         },
         // Live notes.tree (2.2): Baum anderswo geaendert -> nachladen. Das erste Ereignis nach einer Pause sofort (Bughunt
         // P13; der Server buendelt Folgeereignisse ohnehin je 2 s), nur Serien kurz sammeln. loadList legt gleichzeitige
         // Aufrufe zusammen.
         treeChanged: function () {
           var now = Date.now(), quiet = now - (S.treeEvAt || 0) > 2500;
           S.treeEvAt = now; clearTimeout(S.treeT);
           if (quiet) loadList().catch(function () {});
           else S.treeT = setTimeout(function () { loadList().catch(function () {}); }, 300);
         }, busy: busy, foreign: function () { return foreign(); },
         setUnread: function (id, on) { var p = byId(id); if (p && !!p.unread !== !!on) { p.unread = !!on; renderTree(); } } },
    editor: function () { return S.editor; },   // fuer Tests/Diagnose
    flush: function () { return S.conflict ? Promise.reject(new Error('conflict')) : save(); },   // Peek: vor dem Schliessen speichern
    init: function (onCount) {
      S.onCount = onCount || S.onCount;
      // Editor.js schon jetzt laden (parallel zu Baum, Diensten und Seite) - geoeffnet wird fast immer eine Seite (P04)
      if (TIPTAP) setTimeout(function () { if (window.HKPmEditor) HKPmEditor.load().catch(function () { /* openPage meldet den Fehler */ }); }, 0);   // pm-editor.js steht nach pages.js
      else loadVendor().catch(function () { /* openPage meldet den Fehler */ });
      var svc = api('GET', '/api/services').then(function (s) { S.services = s; }).catch(function () {});
      if (!EMBED && S.gal == null) galLoad().catch(function () {});       // 2.5: Galerie da? (aus/aelterer Server: Eintraege weg)
      return Promise.all([loadList(), svc]).then(function () {
        // Einstieg aus der Seitenleiste von Heute/Chats (static/side.js): /notes?v=tasks|events, ?trash, ?archive, ?graph, ?qs, ?new;
        // ?gallery = Vorlagengalerie (Schnellaktion "Aus Vorlage …" auf Heute)
        var q = new URLSearchParams(location.search), go = q.get('v'), newArg = q.get('new'), mine = ['v', 'trash', 'archive', 'graph', 'qs', 'new', 'gallery'], want = {};
        if (mine.some(function (k) { return q.has(k); })) {
          mine.forEach(function (k) { want[k] = q.has(k); q.delete(k); });
          var rest = q.toString(); history.replaceState(null, '', location.pathname + (rest ? '?' + rest : '') + location.hash);
        }
        if (go === 'tasks' || go === 'events') {
          showView(go);
          // 2.5 (Desktop-Huelle, saga://new-task): /notes?v=tasks&new=task -> Eingabe "Neue Aufgabe" gleich fokussieren
          if (go === 'tasks' && newArg === 'task') (function wait(n) {
            var inp = document.querySelector('#pg-view-body .etk-add');
            if (inp && !inp.disabled) { inp.focus(); return; }
            if (n < 50 && VIEW !== 'events') setTimeout(function () { wait(n + 1); }, 100);
          })(0);
          return;
        }
        if (want.trash) { showTrash(); return; }
        if (want.archive) setTimeout(showArchive, 0);
        if (want.graph && $('pg-graph-btn')) setTimeout(function () { $('pg-graph-btn').click(); }, 0);
        if (want.qs) setTimeout(openQS, 0);
        if (newArg === 'blank' && !EMBED) setTimeout(function () { newPage(null); }, 0);              // Strg/⌘+Alt+N auf Heute/Chats
        else if (want['new'] && $('pg-new')) setTimeout(function () { $('pg-new').click(); }, 0);
        if (want.gallery && S.gal !== false && !EMBED) setTimeout(function () { openGallery(null); }, 0);
        var fromHash = parseInt(location.hash.slice(1), 10), last = +HK.store('hk-pg-last');
        if (fromHash && !anyById(fromHash)) return openPage(fromHash);       // alte/fremde Adresse: Server fragen ("Kein Zugriff")
        var start = anyById(fromHash) || byId(last) || children(null)[0];
        if (start) return openPage(start.id);
        setLocation();
      });
    }
  };

  // --- Design-Runde 04 (UX-15, AE-17): leere Seite als Einladung (nur Tiptap) -----------------------------------------
  // Unter dem leeren Dokument einer Seite (nicht Datenbank/Eintrag, nur mit Bearbeiten-Recht) eine leise Liste "Einfach
  // losschreiben – oder starten mit:". Rein visuell: aendert das Dokument nicht, verschwindet beim ersten Zeichen und kommt
  // wieder, wenn die Seite wieder leer ist. Tastatur im leeren ersten Absatz: Pfeil hoch/runter markiert, Enter startet,
  // Esc blendet aus; ohne Markierung tippt man normal. Aktionen wie im Menue "+ Neue Seite" bzw. im /-Menue.
  var US = { box: null, i: -1, off: false, pageId: null, X: null, items: [] };
  var US_IC = {
    gal: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    db: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/>',
    imp: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
    ai: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z"/>'
  };
  function usPm() {                                   // Kern des Tiptap-Editors (static/pm-editor.js, Erweiterungs-Schnittstelle)
    if (!US.X && window.HKPmEditor && typeof HKPmEditor.use === 'function' && window.SagaPM) HKPmEditor.use(function (X) { US.X = X; return null; });
    return US.X && US.X.ed ? US.X.ed() : null;
  }
  function usEmpty(ed) {
    var d = ed.state.doc;
    if (d.childCount === 0) return true;
    if (d.childCount !== 1) return false;
    var f = d.firstChild; return f.type.name === 'paragraph' && f.content.size === 0;
  }
  function usWanted() {
    if (!TIPTAP || EMBED || !S.cur || S.cur.kind === 'database' || !canEdit() || readOnly() || $('pg-editor').hidden) return false;
    var par = S.cur.parent_id && anyById(S.cur.parent_id);
    if (par && par.kind === 'database') return false;          // Eintrag einer Datenbank: keine Seiten-Einladung
    var ed = usPm(); return !!(ed && ed.isEditable && usEmpty(ed));
  }
  function usActions() {
    var out = [], pid = S.cur.id, ai = window.HKAI && HKAI.state && HKAI.state();
    if (S.gal !== false) out.push({ k: 'gal', t: T('Vorlage aus der Galerie …'), run: function () { openGallery(pid); } });
    out.push({ k: 'db', t: T('Datenbank (Tabelle, Board …)'), run: usDatabase });
    if (!remoteId(pid)) out.push({ k: 'imp', t: T('Importieren (Markdown, CSV, Notion)'), run: function () { openImport({ parentId: pid }); } });
    if (ai) out.push({ k: 'ai', t: T('Mit {name} entwerfen …', { name: (ai.persona && ai.persona.name) || T('Saga KI') }),
                       run: function () { HKAI.open('ask', T('Entwirf mir eine Seite zu') + ' '); } });
    return out;
  }
  // Datenbank: neue Datenbank unter dieser Seite anlegen und an Stelle des leeren Absatzes einbetten (wie /Datenbank +
  // "+ Neue Datenbank hier", in einem Schritt); ohne Tiptap-Kern: als Unterseite (wie "+ Neue Seite" -> Datenbank)
  function usDatabase() {
    var page = S.cur, ed = usPm();
    if (!ed || !US.X.nodeOf || !ed.schema.nodes.database) return newDatabase(page.id);
    api('POST', '/api/notes', { kind: 'database', title: T('Neue Datenbank'), icon: '🗃️', parent_id: page.id, link: false })
      .then(function (d) { return loadList().then(function () { return d; }); })
      .then(function (d) {
        var e2 = usPm(); if (!e2 || S.cur !== page || !usEmpty(e2)) return;
        var nb = US.X.nodeOf({ type: 'database', data: { db: d.id }, id: US.X.newId() }), P2 = schemaOf(e2);
        var tr = e2.state.tr, doc = tr.doc;
        tr.replaceWith(0, doc.content.size, [nb, P2.nodes.paragraph.create({ id: US.X.newId() })]);
        e2.view.dispatch(tr.scrollIntoView());
      })
      .catch(function (err) { HK.toast(T('Datenbank nicht angelegt: {err}', { err: err.message })); });
  }
  function schemaOf(ed) { return ed.schema || ed.state.schema; }
  function usMark(i) {
    US.i = i;
    US.items.forEach(function (b, j) { b.classList.toggle('on', j === i); b.setAttribute('aria-selected', j === i ? 'true' : 'false'); });
    if (US.say) US.say.textContent = i >= 0 && US.items[i] ? US.items[i].textContent : '';
  }
  function usHide() { if (US.box) { US.box.remove(); US.box = null; US.items = []; US.i = -1; } }
  function usShow() {
    if (US.box && US.box.isConnected) return;
    var acts = usActions(), box = el('div', 'ux-start'), head = el('div', 'ux-start-h', T('Einfach losschreiben – oder starten mit:'));
    head.id = 'ux-start-h'; box.appendChild(head);
    var list = el('div', 'ux-start-l'); list.setAttribute('role', 'listbox'); list.setAttribute('aria-labelledby', 'ux-start-h');
    box.contentEditable = 'false';
    US.items = acts.map(function (a, j) {
      var b = el('button', 'ux-start-i'); b.type = 'button'; b.setAttribute('role', 'option'); b.setAttribute('aria-selected', 'false');
      b.dataset.k = a.k; b.tabIndex = -1;
      var ic = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      ic.setAttribute('viewBox', '0 0 24 24'); ic.setAttribute('aria-hidden', 'true'); ic.setAttribute('class', 'ux-start-ic'); ic.innerHTML = US_IC[a.k];
      b.appendChild(ic); b.appendChild(el('span', null, a.t));
      b.addEventListener('mousedown', function (e) { e.preventDefault(); });      // Schreibmarke bleibt im Editor
      b.addEventListener('click', function () { usRun(j); });
      list.appendChild(b); return b;
    });
    box.appendChild(list);
    US.say = el('div', 'sr-only'); US.say.setAttribute('aria-live', 'polite'); box.appendChild(US.say);
    US.acts = acts; US.i = -1;
    $('pg-editor').appendChild(box); US.box = box;
  }
  function usRun(j) {
    var a = US.acts && US.acts[j]; if (!a) return;
    usMark(-1); a.run();                              // Liste bleibt: abgebrochene Galerie/Import -> Seite weiter leer
  }
  function usSync() {
    US.t = 0;
    var id = S.cur ? S.cur.id : null;
    if (id !== US.pageId) { US.pageId = id; US.off = false; usHide(); }
    var want = usWanted();
    if (!want) { var ed = usPm(); if (ed && !usEmpty(ed)) US.off = false; usHide(); return; }
    if (US.off) { usHide(); return; }
    usShow();
  }
  function usSoon() { if (!US.t) US.t = requestAnimationFrame(usSync); }
  if (TIPTAP && $('pg-editor') && window.MutationObserver) {
    new MutationObserver(function (ms) {
      if (US.box && ms.every(function (m) { return US.box.contains(m.target); })) return;      // eigene Aenderungen
      usSoon();
    }).observe($('pg-editor'), { childList: true, subtree: true, characterData: true });
    document.addEventListener('hk-page-open', usSoon);
    // Tastatur: vor ProseMirror (Capture am Container), nur im leeren ersten Absatz bei sichtbarer Liste
    $('pg-editor').addEventListener('keydown', function (e) {
      if (!US.box || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
      var pm = e.target.closest && e.target.closest('.ProseMirror'); if (!pm) return;
      var n = US.items.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); e.stopPropagation();
        usMark(e.key === 'ArrowDown' ? (US.i + 1 >= n ? -1 : US.i + 1) : (US.i < 0 ? n - 1 : US.i - 1));
      } else if (e.key === 'Enter' && US.i >= 0 && !e.shiftKey) {
        e.preventDefault(); e.stopPropagation(); usRun(US.i);
      } else if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation(); US.off = true; usHide();
      }
    }, true);
  }

  window.addEventListener('hashchange', function () {
    var id = parseInt(location.hash.slice(1), 10), bm = location.hash.match(/^#-?\d+:(.+)$/);
    if (id && S.cur && S.cur.id === id && bm) { showBlock(decodeURIComponent(bm[1])); return; }
    // schon offen - es sei denn, inzwischen ist eine andere Seite angefordert (schnelles Wechseln: S.cur hinkt hinterher)
    if (!id || (S.cur && S.cur.id === id && (S.wantId == null || S.wantId === id))) return;
    // Unbekannte ID (z.B. gerade per Schaltflaeche angelegt): erst Seitenliste neu laden, dann oeffnen
    (anyById(id) ? Promise.resolve() : loadList()).then(function () { openPage(id); });
  });
  // Eigene Notizen-Seite (/notes): selbst starten
  if (document.body.classList.contains('notes-page')) window.HKPages.init();
})();
