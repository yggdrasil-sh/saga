// Saga - Gedaechtnis als Raum (Bugs-DB 3771, docs/MEMORY.md 16). Zusaetzlich zum Graphen (static/graph.js bleibt, wie er
// ist): die eigene gebundene Gedaechtnis-Datenbank als Sternenhimmel um den Ich-Kern. Abstand zum Kern = Bewusstheit (vom
// Server, nach einem recall hier nachgefuehrt), Groesse nach Abrufen, Nachleuchten 24 h, Puls-Ringe, Faeden (Schattenmodus),
// Anordnung "Nach Projekt" (Sektoren je Projekt, Hoehe je Art) oder "Nach Aehnlichkeit" (Richtungen und Wolken vom Server
// aus den Embeddings). Daten: GET /api/memory/space (saga/memory_space.py); Anordnung je Konto per PUT gemerkt.
// Eigenes, kleines WebGL (gl.POINTS mit Shader fuer Gluehen/Hof/Ring, gl.LINES fuer Faeden, Sternenstaub als Punkte),
// keine Fremdbibliothek und kein CDN (CSP script-src 'self'). Auswahl ohne Raycaster: Bildschirm-Projektion, naechster
// Punkt im Radius. Die Schleife laeuft nur, solange sich etwas bewegt (Drehen, Gleiten, Puls), und nie im verborgenen Tab.
// prefers-reduced-motion: kein Drehen, kein Aufsteigen, kein Atmen; statt Puls ein ruhiger Ring (~4 s) wie im Graphen (2595).
// Live: hk-live memory.recalled {ids, schatten} -> Treffer steigen ~6 s zum Kern, Strahlen vom Kern, Zaehler und Bewusstheit
// werden nachgefuehrt (wie recalled() in static/graph.js) und sie sinken naeher als vorher zurueck. Die Suche unten zaehlt
// NICHT als Abruf (nur hervorheben). Alle Texte per textContent.
(function () {
  'use strict';
  var HK = window.HK, T = window.T;
  var root = document.getElementById('m3');
  if (!HK || !root || !T) return;
  function $(id) { return document.getElementById(id); }
  var cv = $('m3-cv'), lab = $('m3-labels'), tip = $('m3-tip'), side = $('m3-side'), leg = $('m3-legend'), hint = $('m3-hint');
  var empty = $('m3-empty'), sub = $('m3-sub');
  var RMq = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
  var NARROW = window.matchMedia ? matchMedia('(max-width: 760px)') : { matches: false };       // Fenster: Handy mit Kopfzeile und Tab-Leiste
  function schmal() { return W <= 760; }                    // Ansicht: kompaktes Layout (3900, @container m3 in mem3d.css)
  var RM = !!RMq.matches;
  var R1 = 5, R2 = 13, DAY = 86400, RISE = 6000, PULSE = 1600, RM_RING = 4000, BEAM = 9000, FOV = 55 * Math.PI / 180;
  var KEY = 'saga-mem3d';
  var ART_COL = { Entscheidung: '#3ee0a1', Fakt: '#6cc4ff', Episode: '#b49cff', Ablauf: '#ffc24b', Lehre: '#ff6f8e', Schnappschuss: '#8d9bb0' };
  var EL = { Ablauf: 0.6, Entscheidung: 0.3, Fakt: 0.05, Lehre: -0.15, Episode: -0.38, Schnappschuss: -0.75 };
  var PAL = ['#3ee0a1', '#ff8fc8', '#6cc4ff', '#ffc24b', '#b49cff', '#ff6f8e', '#7ef0a8', '#f59e6c', '#5fd3d6', '#d6a4ff', '#c3e66e', '#ff9f7a'];
  var NONE = '#9aa6b8', CORE_C = '#d9fff0', ACC = '#3ee0a1';

  // --- kleine Helfer ---------------------------------------------------------------------------------------------------
  function rnd(s) { var x = Math.sin(s * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); }
  function hex(c) { var m = /^#?([0-9a-f]{6})$/i.exec(c) || ['', '9aa6b8']; var v = parseInt(m[1], 16); return [(v >> 16 & 255) / 255, (v >> 8 & 255) / 255, (v & 255) / 255]; }
  function css(rgb) { return 'rgb(' + rgb.map(function (x) { return Math.round(x * 255); }).join(',') + ')'; }
  function mix(a, b, k) { return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]; }
  function len3(v) { return Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function dot(rgb) { var i = el('i', 'm3-dot'); i.style.background = css(rgb); i.style.boxShadow = '0 0 8px ' + css(rgb); return i; }
  function prefs() { var p = {}; try { p = JSON.parse(HK.store(KEY) || '{}') || {}; } catch (e) { p = {}; } return p; }
  function savePrefs() { HK.store(KEY, JSON.stringify({ c: mode, spin: spinPref })); }
  function loc() { return HK.locale || window.SAGA_LOCALE || undefined; }
  function fmtDT(s) {
    if (!s) return T('noch nie');
    try { return new Date(s * 1000).toLocaleString(loc(), { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }); }
    catch (e) { return new Date(s * 1000).toLocaleString(); }
  }
  function fmtD(s) { try { return new Date(s * 1000).toLocaleDateString(loc()); } catch (e) { return new Date(s * 1000).toLocaleDateString(); } }
  function num(x) { try { return Number(x).toLocaleString(loc(), { maximumFractionDigits: 2 }); } catch (e) { return String(x); } }

  // --- Zustand ---------------------------------------------------------------------------------------------------------
  var D = null, N = [], byId = {}, LINKS = [], SKEW = 0, layout = 'projekt', sens = false;
  var P = prefs(), mode = ['art', 'proj', 'gef'].indexOf(P.c) >= 0 ? P.c : 'art';
  var spinPref = P.spin !== false, spin = spinPref && !RM;
  var hiddenA = {}, hiddenP = {}, snapOn = false, snapArt = null;
  var ARTC = [], PROJC = [], AZ = {}, SPREAD = 1.5;
  var sel = null, hover = null, lastFind = null, lastRecall = null;
  var pulses = [], beams = [];
  var view = { th: 0.9, ph: 1.15, R: 30, tgt: [0, 0, 0], ox: 0, oy: 0 }, goal = { R: 30, tgt: [0, 0, 0] }, fitted = false;
  var ptrs = {}, nptr = 0, drag = 0, pinch = 0;
  function serverNow() { return Date.now() / 1000 + SKEW; }
  function baseR() {                                         // so weit weg, dass die aeussere Schale in die schmale Seite passt
    var fit = (R2 + 1) / (Math.tan(FOV / 2) * Math.min(1, W / H));
    return Math.max(schmal() ? 36 : 30, Math.min(70, fit));
  }

  // Bewusstheit wie der Server (saga/memory_space.py bewusstheit, docs/MEMORY.md 16.2) - fuer das Nachfuehren nach einem recall
  function aware(n, t) {
    var rec = n.last ? Math.exp(-Math.max(0, t - n.last) / DAY / 5) : 0;
    if (n.date) rec = Math.max(rec, 0.55 * Math.exp(-Math.max(0, t - n.date) / DAY / 3));
    var w = n.w == null ? 5 : Math.max(0, Math.min(10, n.w));
    return Math.max(0, Math.min(1, 0.5 * rec + 0.32 * Math.min(1, Math.log(1 + n.abr) / Math.log(30)) + 0.18 * w / 10));
  }
  function size(n) { return 0.55 + 0.3 * Math.sqrt(Math.min(n.abr, 50)); }
  function artName(n) { return n.ai >= 0 ? D.arten[n.ai] : null; }
  function projName(n) { return n.pi >= 0 ? D.projekte[n.pi] : null; }

  // --- Farben ----------------------------------------------------------------------------------------------------------
  function buildColors() {
    var used = {};
    ARTC = D.arten.map(function (a) { if (ART_COL[a]) { used[ART_COL[a]] = 1; return hex(ART_COL[a]); } return null; });
    var k = 0;
    ARTC = ARTC.map(function (c) {
      if (c) return c;
      while (used[PAL[k % PAL.length]] && k < PAL.length) k++;
      var h = PAL[k % PAL.length]; k++; used[h] = 1; return hex(h);
    });
    PROJC = D.projekte.map(function (_p, i) { return hex(PAL[i % PAL.length]); });
  }
  var GREY = hex('#8794a8'), NEG = hex('#ff6f61'), POS = hex('#7ef0a8');
  function valCol(v) { if (v == null) return GREY; return v < 0 ? mix(GREY, NEG, Math.min(1, -v * 1.6)) : mix(GREY, POS, Math.min(1, v * 1.3)); }
  function artCol(n) { return n.ai >= 0 ? ARTC[n.ai] : hex(NONE); }
  function colorOf(n) { return mode === 'art' ? artCol(n) : mode === 'proj' ? (n.pi >= 0 ? PROJC[n.pi] : hex(NONE)) : valCol(n.v); }
  function recolor() { N.forEach(function (n) { n.col = colorOf(n); }); }

  // --- Anordnung -------------------------------------------------------------------------------------------------------
  function sectors() {
    var cnt = {}; N.forEach(function (n) { cnt[n.pi] = (cnt[n.pi] || 0) + 1; });
    var keys = D.projekte.map(function (_p, i) { return i; }).filter(function (i) { return cnt[i]; });
    if (cnt[-1]) keys.push(-1);
    AZ = {};
    keys.forEach(function (k, i) { AZ[k] = 0.2 + i * 2 * Math.PI / Math.max(1, keys.length); });
    SPREAD = Math.min(1.5, 2 * Math.PI / Math.max(1, keys.length) * 0.8);
    return keys;
  }
  function elOf(n) {
    var a = artName(n);
    if (a != null && EL[a] != null) return EL[a];
    return n.ai >= 0 ? (rnd(n.ai + 0.37) - 0.5) * 0.9 : 0;
  }
  function home(n) {
    var b = n.b, out;
    if (layout === 'aehnlich') {
      var d = [n.dir[0] + (rnd(n.id * 11) - 0.5) * 0.12, n.dir[1] + (rnd(n.id * 13) - 0.5) * 0.12, n.dir[2] + (rnd(n.id * 17) - 0.5) * 0.12];
      var L = len3(d) || 1, r = 4.6 + (1 - b) * 8 + rnd(n.id * 7);
      out = [d[0] / L * r, d[1] / L * r, d[2] / L * r];
    } else {
      var rr = 2.4 + (1 - b) * (R2 - 2.6) + rnd(n.id * 7) * 1.2, az = (AZ[n.pi] || 0) + (rnd(n.id) - 0.5) * SPREAD;
      var e = elOf(n) + (rnd(n.id * 3) - 0.5) * 0.55;
      out = [rr * Math.cos(e) * Math.cos(az), rr * Math.sin(e), rr * Math.cos(e) * Math.sin(az)];
    }
    n.home = out;
  }

  // --- Daten -----------------------------------------------------------------------------------------------------------
  function ingest(d) {
    D = d; layout = d.layout === 'aehnlich' ? 'aehnlich' : 'projekt';
    SKEW = d.now ? d.now - Date.now() / 1000 : 0;
    var F = {}; (d.felder || []).forEach(function (k, i) { F[k] = i; });
    var old = byId; byId = {};
    N = (d.nodes || []).map(function (r) {
      var n = { id: r[F.id], t: r[F.titel] || T('Unbenannt'), kurz: r[F.kurz] || '', ai: r[F.art], pi: r[F.projekt],
                tags: (r[F.schlagworte] || []).map(function (i) { return d.schlagworte[i]; }), w: r[F.wichtigkeit], v: r[F.valenz],
                abr: r[F.abrufe] || 0, last: r[F.letzter_abruf], date: r[F.angelegt], b: r[F.bewusstheit], fl: r[F.merker] || 0,
                dir: r[F.richtung] || [0, 1, 0], cl: r[F.wolke], show: true, rise: 0, links: [] };
      byId[n.id] = n;
      return n;
    });
    snapArt = null;
    N.forEach(function (n) { if ((n.fl & 1) && n.ai >= 0 && snapArt == null) snapArt = n.ai; });
    buildColors(); recolor(); sectors();
    N.forEach(function (n) { home(n); var o = old[n.id]; n.pos = o && o.pos ? o.pos.slice() : n.home.slice(); });
    var mx = 0; (d.links || []).forEach(function (l) { mx = Math.max(mx, l[2]); });
    LINKS = [];
    (d.links || []).forEach(function (l) {
      var a = byId[l[0]], b = byId[l[1]]; if (!a || !b) return;
      var x = { a: a, b: b, s: mx ? l[2] / mx : 0, w: l[2] }; LINKS.push(x);
      a.links.push({ n: b, s: x.s, w: x.w }); b.links.push({ n: a, s: x.s, w: x.w });
    });
    N.forEach(function (n) { n.links.sort(function (x, y) { return y.w - x.w; }); });
    if (sel && sel !== 'core') sel = byId[sel.id] || null;
    if (lastFind) lastFind.res = lastFind.res.map(function (x) { return [byId[x[0].id], x[1]]; }).filter(function (x) { return x[0]; });
    if (lastRecall) lastRecall.res = lastRecall.res.map(function (x) { return byId[x.id]; }).filter(Boolean);
    applyFilter(); renderTools(); renderLeg(); renderLabels(); renderSide(); renderHint();
  }
  var loading = null;
  function load() {
    if (loading) return loading;
    loading = HK.api('GET', '/api/memory/space' + (sens ? '?sens=1' : '')).then(function (d) {
      loading = null;
      if (!d.bound) { showEmpty('bound'); return; }
      empty.hidden = true;
      ingest(d); wake();
    }, function (e) {
      loading = null;
      if (e && e.status === 401) return;
      if (HK.toast) HK.toast(T('Das Gedächtnis konnte nicht geladen werden.'));
    });
    return loading;
  }

  // --- Oberflaeche: Werkzeuge, Legende, Hinweise --------------------------------------------------------------------------
  function press(b, on) { b.setAttribute('aria-pressed', on ? 'true' : 'false'); }
  function renderTools() {
    [].forEach.call($('m3-lay').querySelectorAll('button'), function (b) { press(b, b.getAttribute('data-l') === layout); });
    [].forEach.call($('m3-col').querySelectorAll('button'), function (b) { press(b, b.getAttribute('data-c') === mode); });
    press($('m3-snap'), snapOn); press($('m3-spin'), spin); press($('m3-sens'), sens);
    $('m3-snap').hidden = !N.some(function (n) { return n.fl & 1; });
    $('m3-sens').hidden = !(D && (D.sens_n > 0 || sens));
    var n = N.length, l = LINKS.length;
    sub.textContent = T('{n} {n:Erinnerung|Erinnerungen}', { n: n }) + ' · ' + T('{n} {n:Faden|Fäden}', { n: l })
      + (D && D.truncated ? ' · ' + T('nur die neuesten') : '');
  }
  function applyFilter() {
    N.forEach(function (n) {
      n.show = !hiddenA[n.ai] && !hiddenP[n.pi] && (!(n.fl & 1) || snapOn);
    });
    if (sel && sel !== 'core' && !sel.show) sel = null;
  }
  function renderLeg() {
    leg.textContent = '';
    if (mode === 'gef') {
      leg.appendChild(el('b', '', T('Gefühlston')));
      [[-1, T('schwer')], [0, T('neutral')], [1, T('schön')]].forEach(function (x) {
        var r = el('div', 'm3-lg'); r.appendChild(dot(valCol(x[0]))); r.appendChild(document.createTextNode(x[1])); leg.appendChild(r);
      });
      leg.setAttribute('aria-label', T('Gefühlston'));
      return;
    }
    var arts = mode === 'art', cnt = {};
    N.forEach(function (n) { var k = arts ? n.ai : n.pi; cnt[k] = (cnt[k] || 0) + 1; });
    leg.appendChild(el('b', '', arts ? T('Arten') : T('Projekte')));
    leg.setAttribute('aria-label', arts ? T('Arten filtern') : T('Projekte filtern'));
    var keys = (arts ? D.arten : D.projekte).map(function (_x, i) { return i; }).filter(function (i) { return cnt[i]; });
    if (cnt[-1]) keys.push(-1);
    keys.forEach(function (k) {
      var name = k < 0 ? (arts ? T('Ohne Art') : T('Ohne Projekt')) : (arts ? D.arten[k] : D.projekte[k]);
      var on = arts ? (k === snapArt ? snapOn && !hiddenA[k] : !hiddenA[k]) : !hiddenP[k];
      var b = el('button', 'm3-lg'); b.type = 'button'; press(b, on);
      b.appendChild(dot(k < 0 ? hex(NONE) : (arts ? ARTC[k] : PROJC[k])));
      b.appendChild(document.createTextNode(name));
      b.appendChild(el('span', '', String(cnt[k])));
      b.addEventListener('click', function () {
        if (arts && k === snapArt) { snapOn = !snapOn; if (snapOn) delete hiddenA[k]; }
        else if (arts) { if (hiddenA[k]) delete hiddenA[k]; else hiddenA[k] = 1; }
        else if (hiddenP[k]) delete hiddenP[k]; else hiddenP[k] = 1;
        applyFilter(); renderLeg(); renderTools(); renderSide(); renderLabels(); wake();
      });
      leg.appendChild(b);
    });
  }
  function renderHint() {
    var h = [];
    if (D && !N.length) h.push(T('Noch keine Erinnerungen.'));
    else if (D && !D.shadow) h.push(T('Ohne Fäden: Der Schattenmodus ist aus.'));
    else if (D && !LINKS.length) h.push(T('Noch keine Fäden.'));
    if (D && layout === 'aehnlich' && N.length) {
      var nv = N.filter(function (n) { return n.fl & 4; }).length;
      if (nv === N.length) h.push(T('Ohne Embeddings keine Ähnlichkeit – die Erinnerungen liegen nach Zufall verteilt.'));
      else if (nv) h.push(T('{n} ohne Vektor – nach Zufall verteilt.', { n: nv }));
    }
    hint.textContent = h.join(' · ');
    hint.hidden = !h.length;
  }
  function showEmpty(kind) {
    empty.textContent = '';
    var box = el('div', 'm3-glass');
    if (kind === 'gl') {
      box.appendChild(el('h2', '', T('3D-Ansicht nicht möglich')));
      box.appendChild(el('p', '', T('Dieser Browser kann die 3D-Ansicht nicht zeichnen (WebGL fehlt oder ist abgeschaltet).')));
      var a = el('a', '', T('Zum Graphen')); a.href = '/notes?graph=1'; box.appendChild(a);
    } else {
      box.appendChild(el('h2', '', T('Noch kein Gedächtnis')));
      box.appendChild(el('p', '', T('Binde unter Einstellungen › Gedächtnis eine eigene Datenbank als Gedächtnis – dann erscheinen deine Erinnerungen hier als Sternenhimmel.')));
      var b = el('button', '', T('Einstellungen öffnen')); b.type = 'button';
      b.addEventListener('click', function () { if (window.HKSettings) HKSettings.open('memory'); });
      box.appendChild(b);
    }
    empty.appendChild(box); empty.hidden = false;
  }

  // --- Beschriftungen ------------------------------------------------------------------------------------------------
  // Reihenfolge = Vorrang: gewaehlter Stern, Ich-Kern, Projekte bzw. Wolken, Ringe, vier meistgenutzte Sterne (3906)
  var labels = [], fest = [];                               // fest: Kopf, Legende, Detailfeld, Suche (messen)
  function mkL(cls, txt, p, n) {
    var d = el('div', 'm3-lb' + (cls ? ' ' + cls : ''), txt); lab.appendChild(d);
    labels.push({ e: d, k: cls, p: p, n: n || null, w: 0, h: 0 });
  }
  function renderLabels() {
    lab.textContent = ''; labels = []; mess = true;
    if (!D) return;
    if (sel && sel !== 'core') mkL('', sel.t, null, sel);
    mkL('core', T('Ich-Kern'), [0, 0.4, 0]);
    if (layout === 'aehnlich') {
      (D.wolken || []).forEach(function (w) {
        if (!w.name || !w.n) return;
        var r = 0.85 * R2, d = w.richtung;
        mkL('sec', w.name, [d[0] * r, d[1] * r, d[2] * r]);
      });
    } else {
      sectors().forEach(function (k) {
        var r = R2 + 2.5, name = k < 0 ? T('Ohne Projekt') : D.projekte[k];
        mkL('sec', name, [r * Math.cos(AZ[k]), 2.2, r * Math.sin(AZ[k])]);
      });
    }
    mkL('ring', T('Bewusst'), [R1, 0, 0]);
    mkL('ring', T('Unterbewusst'), [R2, 0, 0]);
    N.filter(function (n) { return n.show; }).sort(function (a, b) { return b.abr - a.abr || a.id - b.id; }).slice(0, 4)
      .forEach(function (n) { if (n.abr > 0 && n !== sel) mkL('', n.t, null, n); });
  }
  function placeLabels() {                                   // nur ganz sichtbar und ohne Ueberdeckung, sonst weglassen (3888, 3906)
    var boxes = fest.slice(), sp = sel && sel !== 'core' ? proj(sel.pos) : null, ring = sp ? Math.min(48, size(sel) * 1.6 * KPX / sp.w) : 0;
    function free(b) {
      for (var i = 0; i < boxes.length; i++) { var c = boxes[i]; if (b[0] < c[2] + 3 && c[0] < b[2] + 3 && b[1] < c[3] + 1 && c[1] < b[3] + 1) return false; }
      return true;
    }
    // Gewaehlter Stern: ist ueber und unter ihm belegt (hohe Legende), die naechste freie Stelle nehmen - neben dem Ring oder an der
    // Kante eines Bedienfelds. Nur weglassen, wenn der Stern selbst verdeckt ist.
    function naechste(s, w, h) {
      var xs = [s.x - w / 2, s.x + ring + 4, s.x - ring - 4 - w], ys = [s.y - 1.4 * h, s.y + 0.4 * h, s.y - h / 2], best = null, bc = 1e9;
      function weg(l, r, v) { return Math.max(l - v, 0, v - r); }
      boxes.forEach(function (c) { xs.push(c[2] + 3, c[0] - w - 3); ys.push(c[3] + 1, c[1] - h - 1); });
      xs.forEach(function (x) {
        x = Math.max(4, Math.min(W - w - 4, x));
        ys.forEach(function (y) {
          var b = [x, y, x + w, y + h], d = Math.hypot(weg(x, x + w, s.x), weg(y, y + h, s.y));
          var k = d + (d < 3 ? 200 : 0) + 0.2 * Math.hypot(x + w / 2 - s.x, y + h / 2 - s.y);       // nah dran, aber nicht auf dem Stern
          if (k < bc && y >= 0 && y + h <= H && free(b)) { bc = k; best = b; }
        });
      });
      return best;
    }
    // Name breiter als der Platz zwischen zwei Bedienfeldern (4275): ueber oder unter dem Stern auf die Luecke kuerzen ("…").
    // Bleibt fast nichts uebrig (unter 72 px): null. Der volle Name steht im Detailfeld.
    function luecke(s, w, h) {
      var best = null;
      [s.y - 1.4 * h, s.y + 0.4 * h].forEach(function (y) {
        var l = 4, r = W - 4;
        boxes.forEach(function (c) {
          if (y >= c[3] + 1 || c[1] >= y + h + 1) return;
          if ((c[0] + c[2]) / 2 < s.x) l = Math.max(l, c[2] + 3); else r = Math.min(r, c[0] - 3);
        });
        var g = Math.min(w, r - l), x = Math.max(l, Math.min(r - g, s.x - g / 2));
        if (y < 0 || y + h > H || s.x < l || s.x > r || g < Math.min(w, 72)) return;
        if (!best || g > best[2] - best[0]) best = [x, y, x + g, y + h];
      });
      return best;
    }
    function verdeckt(s) { return s.x < 0 || s.x > W || s.y < 0 || s.y > H || boxes.some(function (c) { return !fern(c, s); }); }
    function fern(b, s) { return Math.hypot(Math.max(b[0] - s.x, 0, s.x - b[2]), Math.max(b[1] - s.y, 0, s.y - b[3])); }
    labels.forEach(function (f) {
      var s = (!f.n || f.n.show) && proj(f.n ? f.n.pos : f.p), b = null, w = f.w, h = f.h, wahl = f.n && f.n === sel;
      if (s) {
        var x = f.k === 'ring' ? s.x + 8 : s.x - w / 2;
        // Namen stehen ueber ihrem Punkt; gewaehlter Stern und Kern duerfen ausweichen, darunter
        var ys = f.k === 'sec' || f.k === 'ring' ? [s.y - h / 2] : wahl || f.k === 'core' ? [s.y - 1.4 * h, s.y + 0.4 * h] : [s.y - 1.4 * h];
        if (x < W && x + w > 0) {                            // am Rand: hineinschieben statt abschneiden
          x = Math.max(4, Math.min(W - w - 4, x));
          for (var i = 0; i < ys.length && !b; i++) { b = [x, ys[i], x + w, ys[i] + h]; if (b[1] < 0 || b[3] > H || !free(b)) b = null; }
          if (!b && wahl && !verdeckt(s)) {                  // ganz, solange der Name am Ring bleibt (hoechstens 48 px), sonst gekuerzt
            b = naechste(s, w, h);
            if (!b || fern(b, s) > 48) b = luecke(s, w, h) || b;
          }
        }
      }
      f.e.style.display = b ? '' : 'none';
      // halbes Pixel Spielraum: (x + w) - x ist durch Rundung oft minimal kleiner als w, dann passt der Name aber ganz
      if (wahl) f.e.style.maxWidth = b && b[2] - b[0] < w - 0.5 ? (b[2] - b[0]).toFixed(1) + 'px' : '';
      if (b) { f.e.style.left = b[0].toFixed(1) + 'px'; f.e.style.top = b[1].toFixed(1) + 'px'; boxes.push(b); }
      // am Auswahlring kein fremder Name: sieht sonst aus wie der des gewaehlten Sterns
      if (f.k === 'core' && sp) boxes.push([sp.x - ring, sp.y - ring, sp.x + ring, sp.y + ring]);
    });
  }

  // --- Seitenleiste -----------------------------------------------------------------------------------------------------
  function chip(rgb, text) { var c = el('span', 'm3-chip'); if (rgb) c.appendChild(dot(rgb)); c.appendChild(document.createTextNode(text)); return c; }
  function openLink(id) { var a = el('a', 'm3-open', T('Seite öffnen')); a.href = '/notes#' + id; return a; }
  function closeBtn() { var x = el('button', 'm3-x', '×'); x.type = 'button'; x.setAttribute('aria-label', T('Schließen')); x.setAttribute('data-x', '1'); return x; }
  function lk(n, right) {
    var b = el('button', 'm3-lk'); b.type = 'button'; b.setAttribute('data-id', n.id);
    b.appendChild(dot(n.col)); b.appendChild(el('span', 'm3-lk-t', n.t));
    if (right != null) b.appendChild(el('span', 'm3-lk-n', right));
    return b;
  }
  // Anderer Inhalt (Stern, Kern, Suche, Abruf) beginnt oben (4275); neu gezeichnet mit demselben Inhalt (Filter, Abruf, Neuladen) bleibt die Stelle
  var gezeigt = null;
  function renderSide() {
    fillSide();
    var neu = sel === 'core' ? 'core' : sel ? sel.id : lastFind || lastRecall;
    if (neu !== gezeigt) side.scrollTop = 0;
    gezeigt = neu;
  }
  function fillSide() {
    side.textContent = ''; mess = true;
    if (!D) { side.classList.add('off'); return; }
    if (sel === 'core') {
      side.appendChild(closeBtn());
      side.appendChild(chip(hex(CORE_C), T('Ich-Kern')));
      var c = D.core;
      side.appendChild(el('h2', '', c && c.titel ? c.titel : T('Ich-Kern')));
      if (c && c.text) side.appendChild(el('p', '', c.text));
      if (!c) side.appendChild(el('p', '', T('Noch kein Ich-Kern gebunden – eine eigene Seite lässt sich unter Einstellungen › Gedächtnis wählen.')));
      if (c) side.appendChild(openLink(c.id));
      side.appendChild(el('h3', '', T('Was die Entfernung zum Kern bedeutet')));
      side.appendChild(el('p', '', T('Nah am Kern liegt, was gerade bewusst ist: frisch abgerufen, oft gebraucht, wichtig. Nach außen hin sinkt eine Erinnerung ins Unterbewusste. Verloren geht nichts, sie kann jederzeit wieder auftauchen.')));
      side.classList.remove('off'); return;
    }
    if (sel) {
      var n = sel, ago = n.last ? (serverNow() - n.last) / 3600 : 1e9;
      side.appendChild(closeBtn());
      if (n.ai >= 0) side.appendChild(chip(artCol(n), artName(n)));
      if (n.pi >= 0) side.appendChild(chip(PROJC[n.pi], projName(n)));
      if (n.fl & 2) side.appendChild(chip(null, T('Sensibel')));
      side.appendChild(el('h2', '', n.t));
      if (n.kurz) side.appendChild(el('p', '', n.kurz));
      var dl = el('dl', 'm3-meta');
      function row(k, v) { dl.appendChild(el('dt', '', k)); dl.appendChild(el('dd', '', v)); }
      if (n.date) row(T('Angelegt'), fmtD(n.date));
      row(T('Abrufe'), String(n.abr));
      row(T('Letzter Abruf'), fmtDT(n.last) + (ago < 24 ? ' · ' + T('leuchtet nach') : ''));
      row(T('Wichtigkeit'), n.w == null ? '–' : T('{n} von 10', { n: num(n.w) }));
      row(T('Bewusstheit'), Math.round(n.b * 100) + ' %');
      side.appendChild(dl);
      if (n.v != null) {
        side.appendChild(el('h3', '', T('Gefühlston {v}', { v: (n.v > 0 ? '+' : '') + num(n.v) })));
        var bar = el('div', 'm3-val'), mk = el('i');
        mk.style.left = 'calc(' + ((Math.max(-1, Math.min(1, n.v)) + 1) / 2 * 100).toFixed(1) + '% - 1px)';
        bar.appendChild(mk); side.appendChild(bar);
      }
      if (n.tags.length) {
        side.appendChild(el('h3', '', T('Schlagworte')));
        var tg = el('div'); n.tags.forEach(function (x) { tg.appendChild(chip(null, x)); }); side.appendChild(tg);
      }
      side.appendChild(el('h3', '', T('Verknüpft mit')));
      var shown = n.links.filter(function (l) { return l.n.show; });
      if (!D.shadow) side.appendChild(el('p', '', T('Fäden gibt es erst mit eingeschaltetem Schattenmodus (Einstellungen › Gedächtnis).')));
      else if (!shown.length) side.appendChild(el('p', '', T('Noch keine Verknüpfung.')));
      shown.slice(0, 40).forEach(function (l) { side.appendChild(lk(l.n, String(Math.round(l.w * 100)))); });
      side.appendChild(openLink(n.id));
      side.classList.remove('off'); return;
    }
    if (lastFind) {
      side.appendChild(closeBtn());
      side.appendChild(chip(hex(ACC), T('Suche')));
      side.appendChild(el('h2', '', '„' + lastFind.q + '“'));
      var rs = lastFind.res.filter(function (x) { return x[0].show; });
      side.appendChild(el('p', '', rs.length ? T('{n} {n:Erinnerung passt|Erinnerungen passen} – nur hervorgehoben, das zählt nicht als Abruf.', { n: rs.length })
        : T('Nichts Passendes gefunden.')));
      rs.forEach(function (x) { side.appendChild(lk(x[0], String(Math.round(x[1] * 100)))); });
      side.classList.remove('off'); return;
    }
    if (lastRecall) {
      side.appendChild(closeBtn());
      side.appendChild(chip(hex(ACC), T('Abruf')));
      side.appendChild(el('h2', '', T('Gerade erinnert')));
      var rr = lastRecall.res.filter(function (x) { return x.show; });
      side.appendChild(el('p', '', T('{n} {n:Erinnerung taucht|Erinnerungen tauchen} ins Bewusstsein auf, leuchtet 24 Stunden nach und wächst mit jedem Abruf.', { n: rr.length })));
      rr.forEach(function (x) { side.appendChild(lk(x, null)); });
      side.classList.remove('off'); return;
    }
    side.classList.add('off');
  }
  side.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.getAttribute('data-x')) { reset(); cv.focus(); return; }
    var id = +b.getAttribute('data-id'); if (id && byId[id]) select(byId[id]);
  });
  function select(n) {
    hover = null; tip.classList.remove('on');
    sel = n;
    if (n === 'core') { goal.tgt = [0, 0, 0]; goal.R = 18; }
    else if (n) { goal.R = 14; }
    else { goal.tgt = [0, 0, 0]; goal.R = baseR(); }
    renderSide(); renderLabels(); wake();
  }
  function reset() { lastFind = null; lastRecall = null; hover = null; tip.classList.remove('on'); select(null); }

  // --- Abrufe (live) und Suche ----------------------------------------------------------------------------------------
  function pulse(n, delay, soft) { pulses.push({ n: n, t0: performance.now() + (RM ? 0 : delay), soft: !!soft }); }
  function rmLater() { if (RM) setTimeout(function () { wake(); }, RM_RING + 80); }
  function recalled(ids, sch) {
    ids = Array.isArray(ids) ? ids.filter(function (x) { return typeof x === 'number' && byId[x]; }) : [];
    sch = Array.isArray(sch) ? sch.filter(function (x) { return typeof x === 'number' && byId[x]; }) : [];
    if (!ids.length && !sch.length) return;
    var t = performance.now(), ts = Math.floor(serverNow()), res = [];
    ids.forEach(function (id, i) {
      var n = byId[id]; n.abr++; n.last = ts; n.b = aware(n, ts); home(n);
      if (!RM) n.rise = t;
      pulse(n, i * 140); pulse(n, i * 140 + 500); beams.push({ n: n, t0: t });
      res.push(n);
    });
    sch.forEach(function (id) { pulse(byId[id], 300, true); });
    lastRecall = { res: res }; rmLater();
    if (!sel && res.length) { lastFind = null; goal.tgt = [0, 0, 0]; goal.R = schmal() ? 30 : 24; }
    renderLabels(); renderSide(); wake();
  }
  document.addEventListener('hk-live', function (e) {
    var d = e.detail; if (!d) return;
    if (d.type === 'memory.recalled' && D) recalled(d.data && d.data.ids, d.data && d.data.schatten);
    else if (d.type === 'resync' && D) load();
  });
  $('m3-find').addEventListener('submit', function (e) {
    e.preventDefault();
    var q = $('m3-q').value.trim(), go = $('m3-go');
    if (!q || !D) return;
    go.disabled = true;
    HK.api('POST', '/api/memory/space/search', { text: q, sens: sens }).then(function (r) {
      go.disabled = false;
      var res = (r.treffer || []).map(function (x) { return [byId[x[0]], x[1]]; }).filter(function (x) { return x[0]; });
      var t = performance.now();
      lastFind = { q: q, res: res }; lastRecall = null; sel = null;
      res.forEach(function (x, i) { pulse(x[0], i * 140); beams.push({ n: x[0], t0: t }); });
      rmLater();
      goal.tgt = [0, 0, 0]; goal.R = schmal() ? 30 : 24;
      renderSide(); renderLabels(); wake();
    }, function (err) {
      go.disabled = false;
      if (HK.toast) HK.toast((err && err.data && err.data.message) || T('Die Suche hat nicht geklappt.'));
    });
  });

  // --- Werkzeuge ---------------------------------------------------------------------------------------------------------
  $('m3-lay').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-l]'); if (!b || !D) return;
    var l = b.getAttribute('data-l'); if (l === layout) return;
    layout = l; N.forEach(home); if (RM) N.forEach(function (n) { n.pos = n.home.slice(); });
    renderTools(); renderLabels(); renderHint(); wake();
    HK.api('PUT', '/api/memory/space', { layout: l }).catch(function () { if (HK.toast) HK.toast(T('Die Anordnung konnte nicht gespeichert werden.')); });
  });
  $('m3-col').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-c]'); if (!b || !D) return;
    mode = b.getAttribute('data-c'); savePrefs(); recolor(); renderTools(); renderLeg(); renderSide(); wake();
  });
  $('m3-snap').addEventListener('click', function () { snapOn = !snapOn; if (snapOn && snapArt != null) delete hiddenA[snapArt]; applyFilter(); renderTools(); renderLeg(); renderLabels(); renderSide(); wake(); });
  $('m3-spin').addEventListener('click', function () { spin = !spin; spinPref = spin; savePrefs(); renderTools(); wake(); });
  $('m3-sens').addEventListener('click', function () { sens = !sens; renderTools(); load(); });     // nur jetzt, nie gemerkt

  // --- WebGL -------------------------------------------------------------------------------------------------------------
  var gl = null;
  try { gl = cv.getContext('webgl', { antialias: true, alpha: false, depth: false }) || cv.getContext('experimental-webgl'); } catch (e) { gl = null; }
  if (!gl) { showEmpty('gl'); window.HKMem3D = { ready: false, gl: false }; return; }
  function shader(type, src) {
    var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('shader: ' + gl.getShaderInfoLog(s));
    return s;
  }
  function program(vs, fs, attrs) {
    var p = gl.createProgram();
    gl.attachShader(p, shader(gl.VERTEX_SHADER, vs)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs));
    attrs.forEach(function (a, i) { gl.bindAttribLocation(p, i, a); });
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('program: ' + gl.getProgramInfoLog(p));
    var u = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (var i = 0; i < n; i++) { var a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
    return { p: p, u: u };
  }
  var BG = program(
    'attribute vec2 a_p; varying vec2 v_u; void main(){ v_u = a_p * 0.5 + 0.5; gl_Position = vec4(a_p, 0.0, 1.0); }',
    'precision mediump float; varying vec2 v_u; uniform vec2 u_r;' +
    'void main(){ vec2 d = (v_u - vec2(0.5, 0.55)) * u_r / max(u_r.x, u_r.y) * 1.414; float r = clamp(length(d) / 0.75, 0.0, 1.0);' +
    ' vec3 c0 = vec3(0.047, 0.102, 0.125), c1 = vec3(0.027, 0.047, 0.071), c2 = vec3(0.020, 0.031, 0.051);' +
    ' vec3 c = r < 0.45 ? mix(c0, c1, r / 0.45) : mix(c1, c2, (r - 0.45) / 0.55); gl_FragColor = vec4(c, 1.0); }', ['a_p']);
  var PT = program(
    'attribute vec3 a_p; attribute vec4 a_c; attribute vec2 a_s; uniform mat4 u_m; uniform float u_k; uniform float u_fog; uniform float u_max;' +
    'varying vec4 v_c; varying float v_k;' +
    'void main(){ vec4 q = u_m * vec4(a_p, 1.0); gl_Position = q; float w = max(q.w, 0.05);' +
    ' gl_PointSize = clamp(a_s.x * u_k / w, 1.5, u_max); float f = a_s.y > 2.5 ? 1.0 : exp(-u_fog * u_fog * w * w);' +
    ' v_c = vec4(a_c.rgb, a_c.a * f); v_k = a_s.y; }',
    'precision mediump float; varying vec4 v_c; varying float v_k;' +
    'void main(){ vec2 d = gl_PointCoord * 2.0 - 1.0; float r = length(d); if (r > 1.0) discard; float a;' +
    ' if (v_k < 0.5) a = r < 0.16 ? mix(1.0, 0.95, r / 0.16) : (r < 0.3 ? mix(0.95, 0.35, (r - 0.16) / 0.14) : 0.35 * pow(1.0 - (r - 0.3) / 0.7, 2.0));' +
    ' else if (v_k < 1.5) a = 0.55 * (1.0 - r);' +
    ' else if (v_k < 2.5) a = 1.0 - smoothstep(0.0, 0.07, abs(r - 0.875));' +
    ' else a = 1.0 - smoothstep(0.3, 1.0, r);' +
    ' a *= v_c.a; gl_FragColor = vec4(v_c.rgb * a, a); }', ['a_p', 'a_c', 'a_s']);
  var LN = program(
    'attribute vec3 a_p; attribute vec4 a_c; uniform mat4 u_m; uniform float u_fog; varying vec4 v_c;' +
    'void main(){ vec4 q = u_m * vec4(a_p, 1.0); gl_Position = q; float w = max(q.w, 0.05); v_c = vec4(a_c.rgb, a_c.a * exp(-u_fog * u_fog * w * w)); }',
    'precision mediump float; varying vec4 v_c; void main(){ gl_FragColor = vec4(v_c.rgb * v_c.a, v_c.a); }', ['a_p', 'a_c']);
  var MAXPT = (gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE) || [1, 64])[1];
  var bgBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, bgBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  // Sternenstaub (fest) und Schalen (gestrichelte Kreise in der Ebene)
  var starArr = [], sc = hex('#6f8aa0');
  for (var si = 0; si < 1400; si++) {
    var sr = 30 + rnd(si + 0.5) * 90, sa = rnd(si * 1.7) * 6.283, se = Math.asin(rnd(si * 2.3) * 2 - 1);
    starArr.push(sr * Math.cos(se) * Math.cos(sa), sr * Math.sin(se), sr * Math.cos(se) * Math.sin(sa), sc[0], sc[1], sc[2], 0.55, 0.18, 3);
  }
  var starBuf = gl.createBuffer(), nStar = starArr.length / 9;
  gl.bindBuffer(gl.ARRAY_BUFFER, starBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(starArr), gl.STATIC_DRAW);
  var shellArr = [], ac = hex(ACC);
  [[R1, 0.5], [R2, 0.28]].forEach(function (s) {
    var seg = 2 * Math.PI / 128, dash = 0.5 / s[0];             // wie dashSize 0,5 / gapSize 0,35 (Bogenlaenge)
    for (var a = 0; a < 2 * Math.PI; a += (0.85 / s[0])) {
      var b = Math.min(a + dash, 2 * Math.PI);
      for (var x = a; x < b - 1e-6; x += seg) {
        var y = Math.min(b, x + seg);
        shellArr.push(s[0] * Math.cos(x), 0, s[0] * Math.sin(x), ac[0], ac[1], ac[2], s[1], s[0] * Math.cos(y), 0, s[0] * Math.sin(y), ac[0], ac[1], ac[2], s[1]);
      }
    }
  });
  var shellBuf = gl.createBuffer(), nShell = shellArr.length / 7;
  gl.bindBuffer(gl.ARRAY_BUFFER, shellBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(shellArr), gl.STATIC_DRAW);
  var ptBuf = gl.createBuffer(), lnBuf = gl.createBuffer(), ptArr = new Float32Array(9 * 4096), lnArr = new Float32Array(7 * 8192);

  // Matrizen (spaltenweise)
  function persp(f, a, n, fa) { var t = 1 / Math.tan(f / 2); return [t / a, 0, 0, 0, 0, t, 0, 0, 0, 0, (fa + n) / (n - fa), -1, 0, 0, 2 * fa * n / (n - fa), 0]; }
  function lookAt(e, c) {
    var z = [e[0] - c[0], e[1] - c[1], e[2] - c[2]], zl = len3(z) || 1; z = [z[0] / zl, z[1] / zl, z[2] / zl];
    var x = [z[2], 0, -z[0]], xl = len3(x) || 1; x = [x[0] / xl, x[1] / xl, x[2] / xl];      // up (0,1,0) x z
    var y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
            -(x[0] * e[0] + x[1] * e[1] + x[2] * e[2]), -(y[0] * e[0] + y[1] * e[1] + y[2] * e[2]), -(z[0] * e[0] + z[1] * e[1] + z[2] * e[2]), 1];
  }
  function mul(a, b) { var o = new Array(16); for (var c = 0; c < 4; c++) for (var r = 0; r < 4; r++) { var s = 0; for (var k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k]; o[c * 4 + r] = s; } return o; }
  var M = null, W = 1, H = 1, DPR = 1, KPX = 1;
  function eye() {
    var s = Math.sin(view.ph);
    return [view.tgt[0] + view.R * s * Math.cos(view.th), view.tgt[1] + view.R * Math.cos(view.ph), view.tgt[2] + view.R * s * Math.sin(view.th)];
  }
  function camera() {                                        // ox/oy: Bild seitlich verschieben, damit die Auswahl neben/ueber dem Detailfeld steht
    var P = persp(FOV, W / H, 0.1, 300), T_ = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, view.ox, view.oy, 0, 1];
    M = mul(mul(T_, P), lookAt(eye(), view.tgt));
  }
  function sideShift() {
    if (!sideB) return [0, 0];
    if (sideB[0] < W / 3) return [0, Math.min(0.55, 1 - (toolB + sideB[1]) / H)];  // Blatt unten: Mitte zwischen Werkzeugen und Blatt
    var x = sideB[0] / 2;                                                          // rechts: Mitte des Rests, mit Abstand zu einer hohen Legende
    if (legB && legB[1] < H / 2 + 60) x = Math.max(x, Math.min((legB[2] + sideB[0]) / 2, legB[2] + 60));
    return [Math.max(-0.6, 2 * x / W - 1), schmal() ? 1 - (toolB + findT) / H : 0];
  }
  // Lage der Bedienfelder: nur messen, wenn sich etwas geaendert hat (mess), nie in jedem Bild
  var mess = true, sideB = null, legB = null, toolB = 72, findT = 0, tools = $('m3-tools');
  function lage(e, dx, dy) { return e.offsetWidth ? [e.offsetLeft + dx, e.offsetTop + dy, e.offsetLeft + dx + e.offsetWidth, e.offsetTop + dy + e.offsetHeight] : null; }
  function mehr() { tools.classList.toggle('mehr', tools.scrollLeft + tools.clientWidth < tools.scrollWidth - 4); }
  function messen() {
    mess = false;
    var top = tools.parentNode, r0 = root.getBoundingClientRect();
    function rand(e) { var r = e.getBoundingClientRect(); return r.width ? [r.left - r0.left, r.top - r0.top, r.right - r0.left, r.bottom - r0.top] : null; }
    toolB = top.offsetTop + tools.offsetTop + tools.offsetHeight;
    root.style.setProperty('--m3-th', toolB + 'px');
    mehr();
    sideB = side.classList.contains('off') ? null : lage(side, 0, 0);
    legB = lage(leg, 0, 0);
    var fb = rand($('m3-findbox')); findT = fb ? fb[1] : H;  // Suche und Hinweis stehen per transform mittig: Rechteck statt offsetLeft
    fest = [lage(tools, top.offsetLeft, top.offsetTop), lage(top.firstElementChild, top.offsetLeft, top.offsetTop), legB, fb, rand(hint), sideB]
      .concat([].map.call(document.querySelectorAll('.cd-btn, .ai-btn'), rand)).filter(Boolean);              // auch die schwebenden Knoepfe unten rechts
    labels.forEach(function (f) { f.e.style.display = f.e.style.maxWidth = ''; });
    labels.forEach(function (f) { f.w = f.e.offsetWidth; f.h = f.e.offsetHeight; });
  }
  tools.addEventListener('scroll', mehr, { passive: true });
  tools.addEventListener('focusin', function (e) {           // 4275: Tab laesst halb sichtbare Knoepfe sonst angeschnitten; nicht bei Maus und Finger
    if (tools.scrollWidth > tools.clientWidth + 4 && e.target.matches(':focus-visible')) e.target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  });
  tools.addEventListener('wheel', function (e) {             // einzeilige Leiste (niedrige Ansicht): Mausrad rollt seitlich
    if (e.deltaX || e.ctrlKey || tools.scrollWidth <= tools.clientWidth + 4) return;
    e.preventDefault(); tools.scrollLeft += e.deltaY;
  }, { passive: false });
  function proj(p) {                                         // Welt -> CSS-Pixel im Bereich (oder null: hinter der Kamera)
    if (!M) return null;
    var x = M[0] * p[0] + M[4] * p[1] + M[8] * p[2] + M[12], y = M[1] * p[0] + M[5] * p[1] + M[9] * p[2] + M[13];
    var z = M[2] * p[0] + M[6] * p[1] + M[10] * p[2] + M[14], w = M[3] * p[0] + M[7] * p[1] + M[11] * p[2] + M[15];
    if (w < 0.1 || z / w > 1 || z / w < -1) return null;
    return { x: (x / w + 1) / 2 * W, y: (1 - y / w) / 2 * H, w: w };
  }
  function resize() {
    if (NARROW.matches) {                                   // Handy: zwischen Kopfzeile und Tab-Leiste
      var hd = document.querySelector('.np-head'), tb = $('mob-tabs');
      var top = hd ? Math.max(0, hd.getBoundingClientRect().bottom) : 54;
      root.style.setProperty('--m3-top', top + 'px');
      if (tb) root.style.setProperty('--m3-bot', (getComputedStyle(tb).display !== 'none' ? Math.max(0, innerHeight - tb.getBoundingClientRect().top) : 0) + 'px');
      else root.style.removeProperty('--m3-bot');
    }
    W = Math.max(1, root.clientWidth); H = Math.max(1, root.clientHeight); DPR = Math.min(2, window.devicePixelRatio || 1);
    cv.width = Math.round(W * DPR); cv.height = Math.round(H * DPR);
    KPX = H / (2 * Math.tan(FOV / 2)); mess = true;
    if (!fitted && W > 1) { goal.R = view.R = baseR(); fitted = true; }
    camera(); wake();
  }

  // --- Schleife --------------------------------------------------------------------------------------------------------
  var running = false, lastT = 0, frames = 0;
  function wake() {
    if (running || document.hidden || !D) return;
    running = true; lastT = performance.now();
    requestAnimationFrame(frame);
  }
  function approach(cur, tgt, k) { return cur + (tgt - cur) * k; }
  function step(t, dt) {
    var busy = false, f = dt / 16.7;
    if (spin && !RM && !nptr) { view.th += 0.0009 * f; busy = true; }
    var k = RM ? 1 : 1 - Math.pow(0.94, f);
    var tg = sel && sel !== 'core' ? sel.pos : goal.tgt;
    var dR = goal.R - view.R; view.R = approach(view.R, goal.R, k); if (Math.abs(dR) > 0.01) busy = true;
    var sh = sideShift(), dx0 = sh[0] - view.ox, dy0 = sh[1] - view.oy;
    view.ox = approach(view.ox, sh[0], k); view.oy = approach(view.oy, sh[1], k); if (Math.abs(dx0) + Math.abs(dy0) > 0.002) busy = true;
    for (var i = 0; i < 3; i++) { var d0 = tg[i] - view.tgt[i]; view.tgt[i] = approach(view.tgt[i], tg[i], k); if (Math.abs(d0) > 0.005) busy = true; }
    var kUp = 1 - Math.pow(0.95, f), kDn = 1 - Math.pow(0.975, f);
    for (var j = 0; j < N.length; j++) {
      var n = N[j], up = n.rise && t - n.rise < RISE, h = n.home, p = n.pos, q;
      if (up) { var L = len3(h) || 1, r = 2.2 + rnd(n.id) * 0.8; q = [h[0] / L * r, h[1] / L * r, h[2] / L * r]; busy = true; }
      else { q = h; if (n.rise) n.rise = 0; }
      if (RM) { p[0] = q[0]; p[1] = q[1]; p[2] = q[2]; continue; }
      var kk = up ? kUp : kDn, dx = q[0] - p[0], dy = q[1] - p[1], dz = q[2] - p[2];
      if (dx * dx + dy * dy + dz * dz > 1e-5) { p[0] += dx * kk; p[1] += dy * kk; p[2] += dz * kk; busy = true; }
      else { p[0] = q[0]; p[1] = q[1]; p[2] = q[2]; }
    }
    var now = performance.now();
    pulses = pulses.filter(function (x) { return now - x.t0 < (RM ? RM_RING : PULSE); });
    beams = beams.filter(function (x) { return now - x.t0 < (RM ? RM_RING : BEAM); });
    if (!RM && (pulses.length || beams.length)) busy = true;        // RM: keine Schleife, ein Zeitgeber raeumt den Ring weg
    return busy;
  }
  function frame(t) {
    var dt = Math.min(100, Math.max(0, t - lastT)); lastT = t; frames++;
    if (mess) messen();
    var busy = step(t, dt);
    draw(t); placeLabels();
    if (busy && !document.hidden) requestAnimationFrame(frame); else running = false;
  }
  var npt = 0, nln = 0;
  function pushP(x, y, z, c, a, s, kind) {
    if (npt * 9 + 9 > ptArr.length) { var na = new Float32Array(ptArr.length * 2); na.set(ptArr); ptArr = na; }
    var o = npt * 9; ptArr[o] = x; ptArr[o + 1] = y; ptArr[o + 2] = z; ptArr[o + 3] = c[0]; ptArr[o + 4] = c[1]; ptArr[o + 5] = c[2];
    ptArr[o + 6] = a; ptArr[o + 7] = s; ptArr[o + 8] = kind; npt++;
  }
  function pushL(p, q, ca, cb, a) {
    if (a <= 0.003) return;
    if (nln * 7 + 14 > lnArr.length) { var na = new Float32Array(lnArr.length * 2); na.set(lnArr); lnArr = na; }
    var o = nln * 7;
    lnArr[o] = p[0]; lnArr[o + 1] = p[1]; lnArr[o + 2] = p[2]; lnArr[o + 3] = ca[0]; lnArr[o + 4] = ca[1]; lnArr[o + 5] = ca[2]; lnArr[o + 6] = a;
    lnArr[o + 7] = q[0]; lnArr[o + 8] = q[1]; lnArr[o + 9] = q[2]; lnArr[o + 10] = cb[0]; lnArr[o + 11] = cb[1]; lnArr[o + 12] = cb[2]; lnArr[o + 13] = a;
    nln += 2;
  }
  var ORIGIN = [0, 0, 0], WHITE = hex(CORE_C);
  function linked(n) { if (!sel || sel === 'core') return true; if (n === sel) return true; for (var i = 0; i < sel.links.length; i++) if (sel.links[i].n === n) return true; return false; }
  function draw(t) {
    camera();
    gl.viewport(0, 0, cv.width, cv.height);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
    gl.useProgram(BG.p); gl.uniform2f(BG.u.u_r, cv.width, cv.height);
    gl.bindBuffer(gl.ARRAY_BUFFER, bgBuf); gl.enableVertexAttribArray(0); gl.disableVertexAttribArray(1); gl.disableVertexAttribArray(2);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_COLOR);       // Bildschirm-Mischung (vormultipliziert)
    // Nebel relativ zur Kameraentfernung (Handy steht weiter weg)
    var fog = 0.022 * 30 / Math.max(12, view.R), tn = serverNow(), selN = sel && sel !== 'core' ? sel : null;
    // Linien: Schalen, Faeden, Hervorhebung, Strahlen
    nln = 0;
    var nShow = 0; for (var q = 0; q < N.length; q++) if (N[q].show) nShow++;
    var dens = Math.min(1, Math.sqrt(260 / Math.max(1, nShow))), lden = Math.min(1, Math.sqrt(500 / Math.max(1, LINKS.length)));
    LINKS.forEach(function (l) {                             // viele Sterne/Faeden: leiser, damit es kein weisser Nebel wird
      if (!l.a.show || !l.b.show) return;
      pushL(l.a.pos, l.b.pos, l.a.col, l.b.col, (selN ? 0.025 : 0.05 + 0.22 * l.s) * lden);
    });
    if (selN) selN.links.slice(0, 40).forEach(function (l) { if (l.n.show) pushL(selN.pos, l.n.pos, selN.col, l.n.col, 0.35 + 0.65 * l.s); });
    var now = performance.now();
    beams.forEach(function (b) { if (b.n.show) pushL(ORIGIN, b.n.pos, WHITE, b.n.col, RM ? 0.6 : Math.max(0, 1 - (now - b.t0) / BEAM)); });
    gl.useProgram(LN.p); gl.uniformMatrix4fv(LN.u.u_m, false, new Float32Array(M)); gl.uniform1f(LN.u.u_fog, fog);
    gl.enableVertexAttribArray(0); gl.enableVertexAttribArray(1); gl.disableVertexAttribArray(2);
    gl.bindBuffer(gl.ARRAY_BUFFER, shellBuf);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
    gl.drawArrays(gl.LINES, 0, nShell);
    if (nln) {
      gl.bindBuffer(gl.ARRAY_BUFFER, lnBuf); gl.bufferData(gl.ARRAY_BUFFER, lnArr.subarray(0, nln * 7), gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
      gl.drawArrays(gl.LINES, 0, nln);
    }
    // Punkte: Hof (Nachleuchten), Knoten, Kern, Puls-Ringe
    npt = 0;
    var br = RM || !spin ? 1 : 1 + 0.06 * Math.sin(t * 0.0012);
    pushP(0, 0, 0, hex(ACC), 0.6, 17 * br, 1);
    for (var i = 0; i < N.length; i++) {
      var n = N[i]; if (!n.show) continue;
      var s = size(n), ago = n.last ? (tn - n.last) / 3600 : 99, g = ago < 24 ? 1 - Math.max(0, ago) / 24 : 0;
      if (g > 0) pushP(n.pos[0], n.pos[1], n.pos[2], n.col, g * (0.2 + 0.25 * dens), s * (RM || !spin ? 4.2 : 4.2 + 0.6 * Math.sin(t * 0.002 + n.id)), 1);
      var dim = linked(n) ? 1 : 0.25;
      pushP(n.pos[0], n.pos[1], n.pos[2], n.col, dim * (0.35 + 0.65 * n.b) * (0.5 + 0.5 * dens), s * 1.25 * (n === selN ? 1.5 : 1) * (n === hover ? 1.25 : 1), 0);
    }
    pushP(0, 0, 0, WHITE, 1, 4.6 * br * (hover === 'core' || sel === 'core' ? 1.2 : 1), 0);
    if (selN) pushP(selN.pos[0], selN.pos[1], selN.pos[2], hex(ACC), 0.9, size(selN) * 3.2, 2);   // Auswahl: fester Ring
    pulses.forEach(function (p) {
      if (!p.n.show) return;
      var a = (now - p.t0) / PULSE, s = size(p.n);
      if (RM) { if (now >= p.t0) pushP(p.n.pos[0], p.n.pos[1], p.n.pos[2], p.n.col, p.soft ? 0.35 : 0.7, s * 2.6, 2); return; }
      if (a < 0 || a > 1) return;
      pushP(p.n.pos[0], p.n.pos[1], p.n.pos[2], p.n.col, (1 - a) * (p.soft ? 0.45 : 0.9), s * (1.5 + a * 6), 2);
    });
    gl.useProgram(PT.p); gl.uniformMatrix4fv(PT.u.u_m, false, new Float32Array(M));
    gl.uniform1f(PT.u.u_k, KPX * DPR); gl.uniform1f(PT.u.u_fog, fog); gl.uniform1f(PT.u.u_max, Math.min(MAXPT, 96 * DPR));
    gl.enableVertexAttribArray(0); gl.enableVertexAttribArray(1); gl.enableVertexAttribArray(2);
    [[starBuf, nStar], [ptBuf, npt]].forEach(function (x, idx) {
      if (!x[1]) return;
      gl.bindBuffer(gl.ARRAY_BUFFER, x[0]);
      if (idx === 1) gl.bufferData(gl.ARRAY_BUFFER, ptArr.subarray(0, npt * 9), gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 36, 0); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 36, 12);
      gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 36, 28);
      gl.drawArrays(gl.POINTS, 0, x[1]);
    });
  }

  // --- Zeigen, Drehen, Zoomen -------------------------------------------------------------------------------------------
  function pick(x, y) {
    var best = null, bd = 1e9, c = proj(ORIGIN);
    if (c) { var rc = Math.max(14, 3.2 * KPX / c.w * 0.35), dc = Math.hypot(c.x - x, c.y - y); if (dc < rc) { best = 'core'; bd = dc * 1.2; } }
    for (var i = 0; i < N.length; i++) {
      var n = N[i]; if (!n.show) continue;
      var p = proj(n.pos); if (!p) continue;
      var rr = Math.max(NARROW.matches ? 16 : 10, size(n) * 1.25 * KPX / p.w * 0.35), d = Math.hypot(p.x - x, p.y - y);
      if (d < rr && d < bd) { bd = d; best = n; }
    }
    return best;
  }
  function local(e) { var r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
  function showTip(n, x, y) {
    if (!n || n === 'core') { tip.classList.remove('on'); return; }
    tip.textContent = ''; tip.appendChild(el('b', '', n.t));
    tip.appendChild(el('span', '', [artName(n), T('{n} {n:Abruf|Abrufe}', { n: n.abr })].filter(Boolean).join(' · ')));
    tip.style.left = Math.min(x + 14, W - 290) + 'px'; tip.style.top = Math.min(y + 14, H - 60) + 'px';
    tip.classList.add('on');
  }
  cv.addEventListener('pointerdown', function (e) {
    try { cv.setPointerCapture(e.pointerId); } catch (x) { /* alter Browser */ }
    ptrs[e.pointerId] = { x: e.clientX, y: e.clientY }; nptr = Object.keys(ptrs).length; drag = 0;
    if (nptr === 2) { var v = Object.keys(ptrs).map(function (k) { return ptrs[k]; }); pinch = Math.hypot(v[0].x - v[1].x, v[0].y - v[1].y); }
    cv.style.cursor = 'grabbing';
  });
  cv.addEventListener('pointermove', function (e) {
    var p = ptrs[e.pointerId], l = local(e);
    if (!p) {
      if (e.pointerType === 'touch') return;
      var h = pick(l[0], l[1]);
      if (h !== hover) { hover = h; wake(); }
      showTip(h, l[0], l[1]); cv.style.cursor = h ? 'pointer' : 'grab';
      return;
    }
    var dx = e.clientX - p.x, dy = e.clientY - p.y; p.x = e.clientX; p.y = e.clientY; drag += Math.abs(dx) + Math.abs(dy);
    if (nptr === 2) {
      var v = Object.keys(ptrs).map(function (k) { return ptrs[k]; }), d = Math.hypot(v[0].x - v[1].x, v[0].y - v[1].y);
      if (d > 0 && pinch > 0) goal.R = Math.min(70, Math.max(6, goal.R * pinch / d));
      pinch = d; wake(); return;
    }
    view.th += dx * 0.006; view.ph = Math.min(2.9, Math.max(0.2, view.ph - dy * 0.006)); tip.classList.remove('on'); wake();
  });
  function up(e) {
    var p = ptrs[e.pointerId]; delete ptrs[e.pointerId]; nptr = Object.keys(ptrs).length; cv.style.cursor = 'grab';
    if (p && drag < 6 && nptr === 0 && e.type === 'pointerup') {
      var l = local(e), n = pick(l[0], l[1]);
      if (n) select(n);
      else if (sel) select(null);
    }
    wake();
  }
  cv.addEventListener('pointerup', up);
  cv.addEventListener('pointercancel', up);
  cv.addEventListener('pointerleave', function (e) { if (e.pointerType !== 'touch' && hover) { hover = null; tip.classList.remove('on'); wake(); } });
  cv.addEventListener('wheel', function (e) { e.preventDefault(); goal.R = Math.min(70, Math.max(6, goal.R * (1 + e.deltaY * 0.001))); wake(); }, { passive: false });
  cv.addEventListener('keydown', function (e) {
    var k = e.key, used = true;
    if (k === 'ArrowLeft') view.th -= 0.12; else if (k === 'ArrowRight') view.th += 0.12;
    else if (k === 'ArrowUp') view.ph = Math.max(0.2, view.ph - 0.1); else if (k === 'ArrowDown') view.ph = Math.min(2.9, view.ph + 0.1);
    else if (k === '+' || k === '=') goal.R = Math.max(6, goal.R * 0.85); else if (k === '-') goal.R = Math.min(70, goal.R * 1.15);
    else used = false;
    if (used) { e.preventDefault(); wake(); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    if (e.target && e.target.closest && e.target.closest('[role=dialog], [role=menu], .hk-modal')) return;     // Dialoge zuerst
    var inSide = side.contains(document.activeElement);
    reset(); if (inSide) cv.focus();
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) wake(); });
  if (RMq.addEventListener) RMq.addEventListener('change', function () { RM = !!RMq.matches; spin = spinPref && !RM; renderTools(); wake(); });
  if (window.ResizeObserver) {
    new ResizeObserver(function () { resize(); }).observe(root);
    var ro = new ResizeObserver(function () { mess = true; wake(); });
    [tools, tools.parentNode, side, leg, hint, $('m3-findbox')].forEach(function (e) { ro.observe(e); });
  } else window.addEventListener('resize', resize);
  if (NARROW.addEventListener) NARROW.addEventListener('change', function () { fitted = false; resize(); });
  resize();
  window.addEventListener('load', resize);                  // Tab-Leiste (_tabbar.html) steht erst nach diesem Skript im Dokument
  load();

  // Fuer Testreihen (tests/browser_gedaechtnis_3d.js): Zustand lesen, ein Bild zeichnen und Pixel zaehlen
  window.HKMem3D = {
    ready: true, gl: true,
    state: function () {
      return { n: N.length, shown: N.filter(function (n) { return n.show; }).length, links: LINKS.length, layout: layout, mode: mode, sens: sens,
               sel: sel === 'core' ? 'core' : sel ? sel.id : null, spin: spin, rm: RM, running: running, frames: frames, R: view.R,
               goalR: goal.R, pulses: pulses.length, beams: beams.length, side: !side.classList.contains('off'), find: !!lastFind, W: W, H: H,
               rising: N.filter(function (n) { return n.rise; }).length, loaded: !!D };
    },
    node: function (id) {
      var n = byId[id]; if (!n) return null;
      var p = proj(n.pos), r = cv.getBoundingClientRect();
      return { id: id, t: n.t, show: n.show, b: n.b, abr: n.abr, last: n.last, r: len3(n.pos), home: len3(n.home), rise: !!n.rise,
               x: p ? r.left + p.x : null, y: p ? r.top + p.y : null, fl: n.fl, cl: n.cl, dir: n.dir, pos: n.pos.slice() };
    },
    core: function () { var p = proj(ORIGIN), r = cv.getBoundingClientRect(); return p ? { x: r.left + p.x, y: r.top + p.y } : null; },
    pixels: function () {                                   // ein Bild zeichnen und sofort lesen (ohne preserveDrawingBuffer)
      draw(performance.now());
      var w = cv.width, h = cv.height, px = new Uint8Array(w * h * 4), lit = 0, hue = 0;
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      for (var i = 0; i < px.length; i += 4) { var m = Math.max(px[i], px[i + 1], px[i + 2]); if (m > 60) lit++; if (px[i + 1] > 120 && px[i + 1] > px[i] + 40) hue++; }
      return { w: w, h: h, lit: lit, green: hue };
    },
    select: function (id) { select(id === 'core' ? 'core' : byId[id] || null); },
    ids: function () { return N.map(function (n) { return n.id; }); },
    pickAt: function (x, y) { var r = cv.getBoundingClientRect(), n = pick(x - r.left, y - r.top); return n === 'core' ? 'core' : n ? n.id : null; },
    renderer: function () { var d = gl.getExtension('WEBGL_debug_renderer_info'); return String(d ? gl.getParameter(d.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)); },
    reload: load
  };
})();
