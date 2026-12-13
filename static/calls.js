// Saga - Anrufe (2.1): 1:1-Audio/Video aus dem Direkt-Chat, WebRTC zwischen den Geraeten, ohne zusaetzlichen Port.
// Signalisierung ueber den Live-Kanal (live.js -> Ereignis 'hk-live': call.ring / call.signal / call.state) und POSTs an
// /api/calls. Jede Signal-Nachricht (SDP, ICE) wird mit dem Chat-Geraeteschluessel signiert und fuer das Zielgeraet
// versiegelt (static/chat-crypto.js, Format saga-call/v1) - der Server sieht weder SDP noch IP-Adressen und kann keinen
// eigenen DTLS-Schluessel unterschieben. Auf der Chat-Seite (Schluessel vorhanden, window.HKChat.callApi) laeuft hier der
// ganze Anruf; auf anderen Seiten nur das Klingeln - "Annehmen" oeffnet den Anruf im Chat-Tab.
// 2.4 (E0, "saga-call v3", Vertrag docs/APP-API.md): Body-Felder pc/caps/n, Neuverhandlung waehrend des Gespraechs nach
// "Perfect Negotiation" (hoeflich = groessere device_id), ICE-Restart bei Abbruch/Netzwechsel, state mit pip/want/path,
// bye. Neuverhandlung und want nur, wenn das Gegenueber sie in caps meldet - 2.1/2.3-Gegenstellen verhalten sich wie
// bisher. Bitrate je Weg (direkt / Relais UDP / Relais TCP) und je Wunsch des Gegenuebers (want small, z. B. Bild-im-Bild)
// ueber RTCRtpSender.setParameters. Bild-im-Bild: Document-PiP (eigene Knoepfe) bzw. Video-PiP, wo der Browser es kann.
// 2.4 (E3, "Bildschirm v2"): Bildschirm als eigene, zweite Videospur (Betriebsart B, eigener Transceiver mit contentHint
// "detail", Neuverhandlung), wenn beide Seiten reneg und screen2 melden - die Kamera laeuft daneben gedrosselt weiter und
// das Gegenueber zeigt Bildschirm gross, Kamera klein (umschaltbar). Sonst wie 2.3 replaceTrack auf dem Kamera-Sender
// (Betriebsart A). Systemton (wo der Browser ihn liefert) wird in die Tonspur gemischt. Vor dem ersten Teilen ein
// Datenschutzhinweis, waehrend des Teilens eine rote Leiste "Du teilst deinen Bildschirm".
// 2.4 (E4/E5, Raum, Vertrag docs/APP-API.md "Anrufe: Mehrgeraete und Gruppen"): ein Anruf kann mehrere PeerConnections
// haben (Mesh: je Geraete-Paar eine, pc = sortiertes Paar, wer hinzukommt bietet allen an). C ist der Raum und zugleich die
// erste Verbindung; jede weitere Verbindung ("Link") ist ein eigenes Objekt mit eigener PeerConnection, das die Felder des
// Raums (eigene Spuren, Bildschirm, Stumm, Fenster) beim Raum liest und schreibt (SHARED). Weiteres eigenes Geraet:
// "Hinzufuegen" (Begleitgeraet ohne Mikrofon und Ton) bzw. "Hierher uebernehmen" (das alte Geraet verlaesst den Anruf, ohne
// Abbruch). Gruppenanrufe in Gruppen-, freien und Seiten-Chats mit Kachelansicht, Sprecher-Hervorhebung ueber den
// Audio-Pegel und Mesh-Bitraten (§1.3). Jedes neue Geraet wird gegen die signierte Geraeteliste seiner Person geprueft.
(function () {
  'use strict';
  var HK = window.HK, T = window.T;
  if (!HK || !document.getElementById('hk-user') || document.body.classList.contains('embed')) return;
  // 2.5 (Anruf-Huelle, static/shell.js): im Rahmen der Huelle klingelt und telefoniert nur die Huelle - kein zweites
  // Klingeln, und das Verlassen einer Seite im Rahmen beendet keinen Anruf
  if (HK.shell && HK.shell()) return;
  var el = HK.el, api = HK.api;
  var CHATS = location.pathname === '/chats';
  var C = null;                                       // laufender Anruf (siehe newCall)
  var RINGS = {};                                     // call_id -> eingehender Dialog {box, d}
  var GONE = {};                                      // call_id -> schon erledigt (abgelehnt/angenommen/vorbei)
  var cfgP = null, cfg = null;
  var mobile = window.matchMedia('(pointer: coarse)').matches;
  // 2.4: Faehigkeiten dieses Clients im signierten Body (offer/answer). reneg = offer/answer waehrend des Gespraechs
  // (auch ICE-Restart), want = beachtet state.want des Gegenuebers, bye = meldet das Verlassen
  // reneg nur, wenn auch der eigene Server sie meldet (GET /api/calls/config -> features)
  // screen2 (E3) = zweite Videospur fuer den Bildschirm; braucht reneg und die Server-Faehigkeit screen2
  // multi (E4/E5) = Raum: weitere Geraete/Personen (join/leave, mehrere PeerConnections) - braucht reneg und multi am Server
  // horn (2.5) = Gruppenanrufe ueber einen Gjallarhorn-Knoten mit Frame-E2E - nur mit Server-Faehigkeit horn und Encoded Transform
  // askmute (2.5, MEETING-SPEC §4.3/§11) = beachtet state.ask_mute eines eigenen Begleitgeraets (Echo-Schutz)
  // frames (2.5 B2, Vertrag S12): Browser-Weg ueber WebSocket an die Saga-Adresse (static/horn-frames.js) - erreicht auch
  // Knoten im Tunnel-Betrieb hinter einem TLS-beendenden Proxy; nur mit Server-Faehigkeit frames und ohne Huellen-Tunnel
  // waiting1 (2.6, Bugs-DB 2029-5 B): dieses Geraet zeigt einen zweiten Anruf waehrend eines Gespraechs als Anklopf-Leiste
  // (holdBar) statt sofort besetzt - nur mit Server-Faehigkeit waiting1 (sonst klingelt der Server nie mit waiting)
  var CAPS_ALL = ['reneg', 'want', 'bye', 'screen2', 'multi', 'horn', 'askmute', 'meshjoin', 'frames', 'waiting1'];   // meshjoin: 2.5 A3 S11
  function feat(x) { return !!(cfg && (cfg.features || []).indexOf(x) >= 0); }
  function myCaps() {
    var c = CAPS_ALL.filter(function (x) {
      return x === 'reneg' ? feat('reneg') : x === 'screen2' ? feat('reneg') && feat('screen2') : x === 'multi' ? feat('reneg') && feat('multi')
        : x === 'waiting1' ? feat('waiting1')
        : x === 'horn' ? feat('reneg') && feat('multi') && feat('horn') && hornCan()
        : x === 'meshjoin' ? feat('reneg') && feat('multi') && feat('horn') && feat('horn_direct1')
        : x === 'frames' ? feat('reneg') && feat('multi') && feat('horn') && feat('frames') && hornCan() && hornFramesCan() && !hornTunnel() : true;
    });
    // 2.5 A3 (Vertrag S10): Medien-Tunnel nur mit der Bruecke der Mac-Huelle - dann bekommt dieses Geraet auch Knoten im
    // Tunnel-Betrieb (Browser ohne Huelle nicht)
    if (c.indexOf('horn') >= 0 && hornTunnel()) c.push('ws');
    return c;
  }
  var RESTART_MAX = 3, DISC_S = 2.5, FAIL_S = 20;    // ICE-Restart: Versuche je Abbruch, Wartezeit bei disconnected, Frist bei failed
  // Bitrate-Regeln je Weg (Konzept 2.4 §1.3), kbit/s. cam/screen/mesh je Strom, H = hoechste Bildhoehe, fps = Bildrate
  var RATES = {
    direct: { cam: 1500, camH: 720, screen: 2500, screenFps: 15, mesh: 600, meshH: 540, audio: 32 },
    'relay-udp': { cam: 1200, camH: 720, screen: 1800, screenFps: 15, mesh: 500, meshH: 540, audio: 32 },
    'relay-tcp': { cam: 800, camH: 540, screen: 1200, screenFps: 8, mesh: 350, meshH: 360, meshFps: 15, audio: 24 }
  };
  var PATHS = ['direct', 'relay-udp', 'relay-tcp'];
  // -> Sende-Parameter fuer eine Spur: kind 'cam'|'screen'|'audio', path, want ('large'|'small'|'off') des Gegenuebers,
  // n Endpunkte (ab 3: Mesh-Werte, E5), h Bildhoehe der Quelle, share = ich teile gerade daneben den Bildschirm (Betriebsart
  // B: Kamera <= 300 kbit/s, ueber Relais TCP aus - Summe je Richtung <= 1,6 Mbit/s, Konzept §4.5)
  var SHARE_CAM = 300;
  function rules(kind, path, want, n, h, share) {
    var r = RATES[path] || RATES.direct, o = {};
    if (kind === 'audio') return { maxBitrate: r.audio * 1000 };
    if (kind === 'screen') {                          // Bildschirm: Text muss lesbar bleiben - want aendert nichts
      o = { maxBitrate: r.screen * 1000, maxFramerate: r.screenFps, degradationPreference: 'maintain-resolution', scaleResolutionDownBy: 1 };
      return o;
    }
    var mesh = (n || 2) >= 3, br = mesh ? r.mesh : r.cam, capH = mesh ? r.meshH : r.camH;
    o = { maxBitrate: br * 1000, scaleResolutionDownBy: h && h > capH ? Math.round(h / capH * 100) / 100 : 1, active: true };
    if (mesh && r.meshFps) o.maxFramerate = r.meshFps;
    if (want === 'small') {                           // Gegenueber zeigt uns klein (Bild-im-Bild, Tab im Hintergrund)
      o.maxBitrate = Math.min(o.maxBitrate, mesh ? 200000 : 300000);
      o.scaleResolutionDownBy = Math.max(2, Math.min(3, (h || 480) / 240));
    } else if (want === 'off') o.active = false;
    if (share && kind === 'cam') {
      o.maxBitrate = Math.min(o.maxBitrate, SHARE_CAM * 1000);
      o.scaleResolutionDownBy = Math.max(o.scaleResolutionDownBy, Math.max(1, (h || 480) / 360));
      o.scaleResolutionDownBy = Math.round(o.scaleResolutionDownBy * 100) / 100;
      if (path === 'relay-tcp') o.active = false;
    }
    return o;
  }
  function bridge() { var b = window.HKChat && window.HKChat.callApi; return b && b.ready() ? b : null; }
  function config(fresh) {
    if (!cfgP || fresh) cfgP = api('GET', '/api/calls/config').then(function (r) { cfg = r; return r; }, function (e) { cfgP = null; throw e; });
    return cfgP;
  }
  function q(s) { return encodeURIComponent(s); }
  function dur(s) { s = Math.max(0, Math.round(s)); var m = Math.floor(s / 60), h = Math.floor(m / 60); m %= 60; s %= 60; return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (s < 10 ? '0' : '') + s; }
  // Symbole (Linien, currentColor) - statt Emoji, damit sie ueberall gleich aussehen
  var ICONS = {
    mic: ['M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z', 'M19 10v2a7 7 0 0 1-14 0v-2', 'M12 19v3'],
    micOff: ['M2 2l20 20', 'M9 9v3a3 3 0 0 0 5.1 2.1', 'M15 9.3V5a3 3 0 0 0-5.9-.6', 'M17 16.9A7 7 0 0 1 5 12v-2', 'M19 10v2c0 .8-.1 1.5-.4 2.2', 'M12 19v3'],
    cam: ['M23 7l-7 5 7 5V7z', 'M3 5h11a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z'],
    camOff: ['M2 2l20 20', 'M23 7l-7 5 7 5V7z', 'M10.7 5H14a2 2 0 0 1 2 2v3.3', 'M16 16v1a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h2'],
    screen: ['M3 4h18a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z', 'M8 21h8', 'M12 17v4', 'M12 13V8', 'M9.5 10.5L12 8l2.5 2.5'],
    phone: ['M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z'],
    x: ['M6 6l12 12', 'M18 6L6 18'],
    pip: ['M3 5h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z', 'M13 12h6v5h-6z'],
    back: ['M3 5h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z', 'M14 10l-4 4', 'M10 10v4h4'],
    swap: ['M7 4L3 8l4 4', 'M3 8h14', 'M17 20l4-4-4-4', 'M21 16H7'],
    spk: ['M11 5L6 9H2v6h4l5 4V5z', 'M15.5 8.5a5 5 0 0 1 0 7', 'M19 5a10 10 0 0 1 0 14'],
    spkOff: ['M11 5L6 9H2v6h4l5 4V5z', 'M23 9l-6 6', 'M17 9l6 6'],
    // 2.5: Kachel-/Sprecheransicht, Teilnehmende
    grid: ['M3 3h7v7H3z', 'M14 3h7v7h-7z', 'M3 14h7v7H3z', 'M14 14h7v7h-7z'],
    spkView: ['M3 3h18v12H3z', 'M3 18h4v3H3z', 'M10 18h4v3h-4z', 'M17 18h4v3h-4z'],
    users: ['M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2', 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M23 21v-2a4 4 0 0 0-3-3.9', 'M16 3.1a4 4 0 0 1 0 7.8'],
    // 2.5 (ANRUF-UI): Schloss und Verkleinern statt Emoji/Zeichen
    lock: ['M5 11h14a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1z', 'M8 11V7a4 4 0 0 1 8 0v4'],
    shrink: ['M4 14h6v6', 'M20 10h-6V4', 'M14 10l7-7', 'M3 21l7-7'],
    // 2.5 Meeting-Ansicht: Vollbild, Anheften, Kachelmenue
    full: ['M8 3H5a2 2 0 0 0-2 2v3', 'M21 8V5a2 2 0 0 0-2-2h-3', 'M3 16v3a2 2 0 0 0 2 2h3', 'M16 21h3a2 2 0 0 0 2-2v-3'],
    pin: ['M12 17v5', 'M9 10.8V4h6v6.8l2.5 3.2h-11z'],
    more: ['M5 12h.01', 'M12 12h.01', 'M19 12h.01'],
    // 2.5 (L8): Person hinzufuegen
    userPlus: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M19 8v6', 'M22 11h-6']
  };
  function icon(name) {
    var NS = 'http://www.w3.org/2000/svg', s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', '2');
    s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round'); s.setAttribute('aria-hidden', 'true');
    ICONS[name].forEach(function (d) { var p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); s.appendChild(p); });
    return s;
  }
  function btn(label, cls, fn, title) {
    var b = el('button', 'cl-btn' + (cls ? ' ' + cls : ''), typeof label === 'string' ? label : null); b.type = 'button';
    if (label && typeof label !== 'string') b.appendChild(label);
    if (title) { b.title = title; b.setAttribute('aria-label', title); }
    if (fn) b.addEventListener('click', fn); return b;
  }

  // --- Klingelton (WebAudio, keine Datei; abschaltbar) ----------------------------------------------------------------
  var AC = null, tone = null, toneKind = '';
  function ringOn() { try { return localStorage.getItem('saga-call-ring') !== '0'; } catch (e) { return true; } }
  function audioCtx() {
    if (!AC) { try { AC = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { AC = null; } }
    if (AC && AC.state === 'suspended') AC.resume().catch(function () {});
    return AC;
  }
  // Browser erlauben Ton erst nach einer Bedienung - beim ersten Klick/Tippen vorbereiten
  document.addEventListener('pointerdown', function unlock() { audioCtx(); document.removeEventListener('pointerdown', unlock, true); }, true);
  function beep(ctx, f, t0, len, vol) {
    var o = ctx.createOscillator(), g = ctx.createGain();
    o.type = 'sine'; o.frequency.value = f; o.connect(g); g.connect(ctx.destination);
    g.gain.setValueAtTime(0, t0); g.gain.linearRampToValueAtTime(vol, t0 + 0.02); g.gain.setValueAtTime(vol, t0 + len - 0.05); g.gain.linearRampToValueAtTime(0, t0 + len);
    o.start(t0); o.stop(t0 + len + 0.02);
  }
  function playTone(kind) {
    stopTone();
    if (kind === 'ring' && !ringOn()) return;
    var ctx = audioCtx(); if (!ctx) return;
    var step = function () {
      var t0 = ctx.currentTime + 0.05;
      if (kind === 'ring') { beep(ctx, 659, t0, 0.35, 0.18); beep(ctx, 554, t0 + 0.4, 0.5, 0.18); }
      else if (kind === 'back') beep(ctx, 425, t0, 1.0, 0.06);
      else { beep(ctx, 480, t0, 0.25, 0.1); beep(ctx, 380, t0 + 0.3, 0.35, 0.1); }
    };
    step();
    if (kind !== 'end') { tone = setInterval(step, kind === 'ring' ? 2600 : 4000); toneKind = kind; }
  }
  function stopTone() { if (tone) { clearInterval(tone); tone = null; } toneKind = ''; ringOutOff(); }
  // Bugs-DB 3141: Raum-Anruf - ist ausser mir (eigene Geraete zaehlen nicht) schon jemand beigetreten?
  // Ticket 3314: eigene Endpunkte ueber mineLeg (me ODER eigene Kennung) - mit chat_v3 aus traegt die Liste kein me
  function othersIn(R) { return (R.legs || []).some(function (x) { return !mineLeg(x) && (!x.state || x.state === 'active'); }); }
  // Bugs-DB 3141: Freizeichen (und Puls) beim Anrufer ueber einen Knoten erst beenden, wenn jemand anderes da ist - mit dem
  // Knoten ist das eigene Geraet schon waehrend des Klingelns verbunden (vorher: nach einem Ton still)
  function backCheck(R) {
    if (toneKind !== 'back' || R !== C || !R.horn || !othersIn(R)) return;
    stopTone();
    if (R.backSt && R.ui && R.ui.st.textContent === R.backSt) { R.ui.st.textContent = ''; R.ui.st.hidden = true; }   // "Klingelt …" aus hornAdopt
    R.backSt = '';
  }
  // Design-Runde 09: ausgehend klingelnd - langsamer Ring-Puls am grossen Avatar (calls.css .cl-win.ringing), bis angenommen/aufgelegt
  function ringOut(c) { var R = roomOf(c); if (R && R.ui && !R.since) R.ui.w.classList.add('ringing'); }
  function ringOutOff() { [].forEach.call(document.querySelectorAll('.cl-win.ringing'), function (w) { w.classList.remove('ringing'); }); }
  // Mehrere Tabs: nur einer klingelt hoerbar (der sichtbare, sonst der erste)
  var bc = null; try { bc = new BroadcastChannel('saga-call'); } catch (e) { bc = null; }
  var claimed = {};
  if (bc) bc.onmessage = function (e) { var m = e.data || {}; if (m.t === 'claim') { claimed[m.id] = true; if (RINGS[m.id] && RINGS[m.id].loud) { RINGS[m.id].loud = false; stopTone(); } } };
  function ringLoud(id) {
    var go = function () { if (!RINGS[id] || claimed[id]) return; RINGS[id].loud = true; if (bc) bc.postMessage({ t: 'claim', id: id }); playTone('ring'); };
    if (document.visibilityState === 'visible') { claimed[id] = false; go(); } else setTimeout(go, 350);
  }

  // --- Eingehender Anruf: Dialog (auf jeder Seite) -----------------------------------------------------------------
  var titleT = null, title0 = document.title;
  function flashTitle(on, name) {
    clearInterval(titleT); titleT = null;
    if (!on) { document.title = title0; return; }
    title0 = document.title; var n = 0;
    titleT = setInterval(function () { document.title = (n++ % 2) ? title0 : '📞 ' + T('{name} ruft an', { name: name }); }, 1000);
  }
  function ring(d) {
    if (!d || !d.call_id || RINGS[d.call_id] || GONE[d.call_id]) return;
    // 2.6 (2029-5 B): Gruppenanruf mit quiet (Nicht stoeren) kommt mit silent - wie bisher nur die Leiste
    if (d.group && !d.dm && (C || d.silent)) { runCheck(); return; }   // 2.5 1:1 ueber Knoten (dm): besetzt wie 1:1        // 2.4 Gruppe: im Gespraech bzw. grosse Gruppe nur die Leiste
    // 2.6 (2029-5 B, waiting1): Anklopfen - kein Klingeln, kein Dialog ueber dem Gespraech, sondern die Leiste im
    // Anruffenster; laeuft das Gespraech nicht hier (anderes Geraet/Tab): stille Leiste nur mit "Ablehnen". freed: das
    // Gespraech in diesem Tab ist gerade zu Ende - dann klingelt der wartende Anruf normal
    if (d.waiting && C && !C.done && C.id !== d.call_id && C.ui) { holdBar(d, 'wait'); return; }
    if (d.waiting && !C && !d.freed) { holdBar(d, 'wait'); return; }
    if (C && C.id !== d.call_id && CHATS && bridge()) {           // telefoniere schon: besetzt (Anrufe ohne waiting)
      api('POST', '/api/calls/' + d.call_id + '/decline', { reason: 'busy' }).catch(function () {});
      return;
    }
    var from = d.from || {}, video = d.media === 'video';
    var box = el('div', 'cl-ring'); box.setAttribute('role', 'alertdialog'); box.setAttribute('aria-live', 'assertive');
    box.setAttribute('aria-label', T('Eingehender Anruf von {name}', { name: from.name || '?' }));
    var av = HK.avatarImg(el('span', 'cl-av', (from.name || '?').charAt(0).toUpperCase()), from.avatar, 56); av.setAttribute('aria-hidden', 'true');
    box.appendChild(av);
    var tx = el('div', 'cl-ring-t');
    tx.appendChild(el('b', null, from.name || from.username || '?'));
    if (d.group && !d.dm) tx.appendChild(el('span', null, (video ? T('Gruppen-Videoanruf …') : T('Gruppenanruf …')) + (from.chat ? ' · ' + from.chat : '')));
    else tx.appendChild(el('span', null, video ? T('Videoanruf …') : T('Anruf …')));
    box.appendChild(tx);
    var bar = el('div', 'cl-ring-b');
    var snd = btn(ringOn() ? '🔔' : '🔕', 'cl-mini', function () {
      try { localStorage.setItem('saga-call-ring', ringOn() ? '0' : '1'); } catch (e) { /* privat */ }
      snd.textContent = ringOn() ? '🔔' : '🔕'; if (ringOn()) ringLoud(d.call_id); else stopTone();
    }, T('Klingelton an/aus'));
    bar.appendChild(snd);
    bar.appendChild(btn(icon('phone'), 'cl-red', function () { decline(d.call_id); }, T('Ablehnen')));
    if (video) bar.appendChild(btn(icon('phone'), 'cl-green', function () { accept(d, false); }, T('Nur mit Ton annehmen')));
    bar.appendChild(btn(icon(video ? 'cam' : 'phone'), 'cl-green cl-big', function () { accept(d, video); }, video ? T('Mit Video annehmen') : T('Annehmen')));
    box.appendChild(bar);
    document.body.appendChild(box);
    RINGS[d.call_id] = { box: box, d: d, loud: false, at: Date.now() };
    ringLoud(d.call_id);
    flashTitle(true, from.name || '?');
    var left = Math.max(5, (d.expires_in != null ? d.expires_in : d.ring_s || 45)) * 1000 + 3000;
    RINGS[d.call_id].t = setTimeout(function () { unring(d.call_id); }, left);    // falls das Ende-Ereignis fehlt
    // Bughunt W04: nach dem Neuladen kam das Ende-Ereignis teils nicht an (klingelte ~45 s weiter) - waehrenddessen alle
    // 5 s nachsehen; Einladung zum Gruppenanruf: nur, solange sie klingelt
    RINGS[d.call_id].poll = setInterval(function () {
      if (!RINGS[d.call_id]) return;
      api('GET', '/api/calls/' + d.call_id).then(function (r) {
        var k = r && r.call; if (!k || !RINGS[d.call_id]) return;
        if (k.state === 'ended' || k.state === 'declined' || (k.state === 'active' && !(d.group && !d.dm))) unring(d.call_id);
      }).catch(function (e) { if (e && e.status === 404) unring(d.call_id); });
    }, 5000);
    var f = box.querySelector('.cl-big'); if (f && document.visibilityState === 'visible') f.focus({ preventScroll: true });
  }
  function unring(id) {
    GONE[id] = true;
    var r = RINGS[id]; if (!r) return;
    clearTimeout(r.t); clearInterval(r.poll); r.box.remove(); delete RINGS[id];
    if (r.loud) stopTone();
    if (r.hold && C && C.ui) idleCheck(C);
    // 2.6: Leisten (Anklopfen, stumm) blinken nie - Titel nur zuruecksetzen, wenn kein klingelnder Dialog mehr da ist
    if (titleT && !Object.keys(RINGS).some(function (k) { return !RINGS[k].hold; })) flashTitle(false);
  }
  function decline(id, reason) {
    unring(id);
    api('POST', '/api/calls/' + id + '/decline', { reason: reason || 'declined' }).catch(function () {});
  }

  // --- 2.6 (Bugs-DB 2029-5 B): Anklopfen und zurueckgehaltene Anrufe ------------------------------------------------
  // Vertrag docs/APP-API.md "Anrufe und eigener Status": call.ring/call.invite mit waiting:true (die Person telefoniert,
  // dieses Geraet meldet waiting1) -> Leiste "{name} klopft an" mit "Beenden und annehmen" / "Ablehnen" (decline busy);
  // call.quiet (eigenes Nicht stoeren bzw. Ruhezeit) -> stille Leiste "Anruf von {name} - stumm" mit "Annehmen" bis ring_s.
  // Beide liegen in RINGS (hold: 'wait' | 'quiet') - Ende-Ereignis, Zeitgrenze und Nachsehen wie beim Klingeln.
  // Kein Klingelton, kein Titel-Blinken; beim Anklopfen ein dezenter Einmal-Ton (abschaltbar wie der Klingelton).
  function knockTone() {
    if (!ringOn()) return;
    var ctx = audioCtx(); if (!ctx) return;
    var t0 = ctx.currentTime + 0.05;
    beep(ctx, 880, t0, 0.14, 0.05); beep(ctx, 880, t0 + 0.32, 0.14, 0.05);
  }
  var HOLDQ = {};                                       // call_id -> stille Leiste wartet auf busyElsewhere
  function holdBar(d, mode, elsewhere, ended) {
    // schon angezeigt bzw. vorbei (z. B. #call-<id> und call.quiet gleichzeitig): sonst zweite Leiste, alter Takt liefe weiter
    if (!d || !d.call_id || RINGS[d.call_id] || GONE[d.call_id]) return;
    var from = d.from || {}, video = d.media === 'video', name = from.name || from.username || '?';
    var R = C && !C.done && C.id !== d.call_id && C.ui ? C : null;     // Gespraech in diesem Tab: Leiste im Anruffenster
    if (mode === 'quiet' && !R && elsewhere === undefined) {
      if (HOLDQ[d.call_id]) return;
      HOLDQ[d.call_id] = true;
      busyElsewhere(d.call_id, ended).then(function (b) { delete HOLDQ[d.call_id]; holdBar(d, mode, b, ended); });
      return;
    }
    if (mode === 'wait' && !R) elsewhere = true;        // Anklopfen ohne Gespraech hier: es laeuft woanders
    var box = el('div', 'cl-' + mode + (R ? '' : ' cl-hold-page'));
    var lbl = mode === 'wait' ? T('{name} klopft an', { name: name })
      : d.why === 'quiet' ? T('Anruf von {name} – stumm (Ruhezeit)', { name: name }) : T('Anruf von {name} – stumm (Nicht stören)', { name: name });
    box.setAttribute('role', 'group'); box.setAttribute('aria-label', lbl);
    var av = HK.avatarImg(el('span', 'cl-av cl-hold-av', name.charAt(0).toUpperCase()), from.avatar, 40); av.setAttribute('aria-hidden', 'true');
    box.appendChild(av);
    var tx = el('div', 'cl-hold-t');
    if (mode === 'wait') {
      tx.appendChild(el('b', null, lbl));
      tx.appendChild(el('span', null, R ? (video ? T('Videoanruf – dein Gespräch läuft weiter') : T('Anruf – dein Gespräch läuft weiter'))
        : d.stuck ? T('Das vorige Gespräch ist auf dem Server noch nicht beendet.')   // 2381: holdTake ohne Ende
        : T('Du telefonierst gerade in einem anderen Tab oder auf einem anderen Gerät.')));
    } else {
      tx.appendChild(el('b', null, name));
      tx.appendChild(el('span', null, (video ? T('Videoanruf') : T('Anruf')) + ' · ' + (d.why === 'quiet' ? T('stumm (Ruhezeit)') : T('stumm (Nicht stören)'))));
    }
    box.appendChild(tx);
    var bar = el('div', 'cl-hold-b');
    if (mode === 'wait') bar.appendChild(btn(T('Ablehnen'), 'cl-pill cl-hold-no', function () { decline(d.call_id, 'busy'); }));
    else bar.appendChild(btn(icon('x'), 'cl-mini cl-hold-x', function () { unring(d.call_id); }, T('Hinweis ausblenden')));   // nur hier weg, kein Ablehnen
    if (R) bar.appendChild(btn(T('Beenden und annehmen'), 'cl-pill cl-hold-go', function () { holdTake(d, video); },
                               T('Aktuelles Gespräch beenden und den Anruf von {name} annehmen', { name: name })));
    box.appendChild(bar);
    (R ? R.ui.w : document.body).appendChild(box);
    // page: Leiste ausserhalb eines Gespraechs hier (holdCheck); ended: wie bei busyElsewhere
    RINGS[d.call_id] = { box: box, d: d, loud: false, at: Date.now(), hold: mode, page: !R, ended: ended };
    if (mode === 'quiet' && !R) quietGo(RINGS[d.call_id], elsewhere);
    if (R && R.ui.say) R.ui.say.textContent = lbl;    // Ansage fuer Bildschirmleser (das Gespraech behaelt den Fokus)
    if (mode === 'wait' && R) knockTone();
    if (R) idleCheck(R);
    var left = Math.max(5, (d.expires_in != null ? d.expires_in : d.ring_s || 45)) * 1000 + 3000;
    RINGS[d.call_id].t = setTimeout(function () { unring(d.call_id); }, left);
    RINGS[d.call_id].poll = setInterval(function () {          // wie beim Klingeln: falls das Ende-Ereignis fehlt
      if (!RINGS[d.call_id]) return;
      api('GET', '/api/calls/' + d.call_id).then(function (r) {
        var k = r && r.call; if (!k || !RINGS[d.call_id]) return;
        if (k.state === 'ended' || k.state === 'declined' || k.state === 'active') unring(d.call_id);
      }).catch(function (e) { if (e && e.status === 404) unring(d.call_id); });
      holdCheck(d.call_id);
    }, 5000);
  }
  // Bugs-DB 2381: "Annehmen" der stillen Leiste ausserhalb eines Gespraechs - nur, wenn sicher nichts woanders laeuft
  // (b === false); b === true: Hinweis "anderer Tab/Geraet"; null (Nachsehen fehlgeschlagen): weder noch
  function quietGo(r, b) {
    var d = r.d, box = r.box, bar = box.querySelector('.cl-hold-b'), go = bar.querySelector('.cl-hold-go');
    var s = box.querySelector('.cl-hold-s'), name = (d.from || {}).name || (d.from || {}).username || '?';
    if (b === true && !s) {
      box.querySelector('.cl-hold-t').appendChild(el('span', 'cl-hold-s',
        T('Du telefonierst gerade in einem anderen Tab oder auf einem anderen Gerät.')));
    } else if (b !== true && s) s.remove();
    if (b === false && !go) {
      bar.appendChild(btn(T('Annehmen'), 'cl-pill cl-hold-go', function () { accept(d, d.media === 'video'); },
                          T('Anruf von {name} annehmen', { name: name })));
    } else if (b !== false && go) {
      if (document.activeElement === go) bar.querySelector('.cl-hold-x').focus({ preventScroll: true });
      go.remove();
    }
  }
  // Bugs-DB 2381: Leisten ausserhalb eines Gespraechs hier pruefen "woanders im Gespraech?" laufend (Takt der Leiste und
  // Ende-Ereignisse), nicht nur beim Erscheinen: die stille Leiste bekommt bzw. verliert "Annehmen"; Anklopfen ohne Gespraech
  // hier wird zum normalen Klingeln, sobald nichts mehr laeuft. Fehlgeschlagenes Nachsehen aendert nichts. Laeuft inzwischen
  // ein Gespraech in diesem Tab, bleibt die Leiste wie sie ist (busyElsewhere zaehlt C nicht).
  function holdCheck(id) {
    var r = RINGS[id]; if (!r || !r.page || r.checking || (C && !C.done)) return;
    r.checking = true;
    busyElsewhere(id, r.ended).then(function (b) {
      r.checking = false;
      if (RINGS[id] !== r || b === null || (C && !C.done)) return;
      if (r.hold === 'quiet') { quietGo(r, b); return; }
      if (b) return;
      clearTimeout(r.t); clearInterval(r.poll); r.box.remove(); delete RINGS[id];     // ohne GONE: klingelt gleich
      var left = (r.d.expires_in != null ? r.d.expires_in : r.d.ring_s || 45) - (Date.now() - r.at) / 1000;
      if (left >= 2) ring(Object.assign({}, r.d, { expires_in: left, freed: true, stuck: false }));
    });
  }
  // "Beenden und annehmen": laufendes Gespraech auflegen (Fenster sofort zu), dann der normale Annehmen-Weg
  function holdTake(d, video) {
    var r0 = RINGS[d.call_id], at = r0 && r0.at || Date.now();   // expires_in gilt ab dem Erscheinen der Leiste
    unring(d.call_id);
    var R = C;
    if (!R || R.done) { accept(d, video); return; }
    var p = hangup(R);
    closeWin(R);
    p.then(function (done) {
      if (done) { accept(d, video); return; }
      // Ende nicht bestaetigt (Netz): nicht annehmen - sonst liefen zwei Gespraeche; der wartende Anruf klingelt wieder
      HK.toast(T('Das Gespräch ließ sich nicht sicher beenden – der Anruf wurde nicht angenommen. Bitte erneut versuchen.'), null, null, 8000);
      delete GONE[d.call_id];
      var left = (d.expires_in != null ? d.expires_in : d.ring_s || 45) - (Date.now() - at) / 1000;
      if (left <= 2) return;
      // Bugs-DB 2381: der Server haelt das Gespraech evtl. noch fuer aktiv (Ende kam nicht an) - dann kein "Annehmen" (waere
      // 409 busy), sondern die Leiste "klopft an" mit "Ablehnen", bis es dort vorbei ist (holdCheck klingelt dann normal).
      // Nachsehen fehlgeschlagen: ebenso (lieber kein Annehmen als ein zweites Gespraech)
      var d2 = Object.assign({}, d, { expires_in: left, freed: true });
      busyElsewhere(d.call_id).then(function (b) {
        if (RINGS[d.call_id] || GONE[d.call_id] || (C && !C.done)) return;
        if (b === false) ring(d2); else holdBar(Object.assign(d2, { stuck: true }), 'wait');
      });
    });
  }
  // 2.6 (Pruefer, Bugs-DB 2376): laeuft ein eigenes Gespraech auf einem anderen Geraet bzw. in einem anderen Tab? Dann bietet
  // die stille Leiste kein "Annehmen" an (seit 2376 lehnt /answer das mit 409 busy ab). -> Promise<bool|null>, null: das
  // Nachsehen ist fehlgeschlagen (Bugs-DB 2381: nicht als "frei" werten)
  // ended: das gerade hier beendete Gespraech (holdFree) - der Server kann es noch kurz als aktiv melden, samt diesem Geraet.
  // Bugs-DB 2393: es zaehlt nur, solange ein ANDERES eigenes Geraet darin ist (Gruppenanruf, in dem das zweite Geraet weiter
  // spricht; 1:1 mit Begleitgeraet bzw. nach der Uebergabe). Wie HoldFlow.busyElsewhere der Android-App.
  function busyIn(calls, id, cur, ended, dev) {
    return (calls || []).some(function (x) {
      if (!x || x.id === id || x.id === cur || x.state !== 'active') return false;
      var mine = x.mine || [];
      if (ended && x.id === ended) return mine.some(function (d) { return d !== dev; });
      return x.kind === 'group' && !x.dm ? mine.length > 0 : x.role === 'caller' || x.role === 'callee' || mine.length > 0;
    });
  }
  function busyElsewhere(id, ended) {
    return api('GET', '/api/calls/active').then(function (r) {
      var dev = '';
      try { dev = (myDev() || {}).id || ''; } catch (e) { /* ohne Chat-Geraet: jedes eigene Geraet zaehlt */ }
      return busyIn(r.calls, id, C ? C.id : null, ended, dev);
    }, function () { return null; });              // Bugs-DB 2381: unbekannt (nicht "frei") - kein Annehmen anbieten
  }
  // Gespraech in diesem Tab zu Ende (finish): Leisten aus dem Anruffenster neu zeigen - ein wartender Anruf klingelt jetzt
  // normal (bzw. klopft beim naechsten Gespraech an, falls gleich eines beginnt), eine stille Leiste bleibt still
  function holdFree(R) {
    var w = R && R.ui && R.ui.w;
    Object.keys(RINGS).forEach(function (id) {
      var r = RINGS[id]; if (!r.hold || !w || !w.contains(r.box)) return;
      clearTimeout(r.t); clearInterval(r.poll); r.box.remove(); delete RINGS[id];
      var left = (r.d.expires_in != null ? r.d.expires_in : r.d.ring_s || 45) - (Date.now() - r.at) / 1000;
      if (left < 2) return;
      setTimeout(function () {                         // nach "Beenden und annehmen" steht der neue Anruf (C) schon
        if (RINGS[id] || GONE[id]) return;
        var d = Object.assign({}, r.d, { expires_in: left, freed: true });
        if (r.hold === 'quiet') holdBar(d, 'quiet', undefined, R.id); else ring(d);
      }, 0);
    });
  }
  function accept(d, video) {
    unring(d.call_id);
    if (d.group) { joinHere(d.call_id, 'member', video); return; }   // 2.4: Gruppenanruf = beitreten
    if (CHATS && bridge()) { answer(d.call_id, video); return; }
    if (CHATS) { HK.toast(T('Zum Annehmen erst Chats auf diesem Gerät einrichten bzw. entsperren.')); return; }
    // Andere Seite: der Anruf laeuft im Chat-Tab (dort liegen die Schluessel dieses Browsers)
    var w = window.open('/chats#call-' + d.call_id + '-' + (video ? 'video' : 'audio'), 'hk-chats');
    if (w) w.focus(); else location.href = '/chats#call-' + d.call_id + '-' + (video ? 'video' : 'audio');
  }

  // --- Medien ---------------------------------------------------------------------------------------------------
  function mediaError(e, video) {
    var n = e && e.name;
    if (n === 'NotAllowedError' || n === 'SecurityError') return video ? T('Kamera/Mikrofon nicht erlaubt – bitte im Browser (Schloss-Symbol neben der Adresse) für diese Seite erlauben.')
      : T('Mikrofon nicht erlaubt – bitte im Browser (Schloss-Symbol neben der Adresse) für diese Seite erlauben.');
    if (n === 'NotFoundError' || n === 'OverconstrainedError') return video ? T('Keine Kamera oder kein Mikrofon gefunden.') : T('Kein Mikrofon gefunden.');
    if (n === 'NotReadableError' || n === 'AbortError') return T('Kamera oder Mikrofon wird gerade von einem anderen Programm benutzt.');
    if (!navigator.mediaDevices || !window.isSecureContext) return T('Anrufe brauchen eine sichere Verbindung (https).');
    return T('Kamera/Mikrofon nicht verfügbar: {err}', { err: (e && e.message) || n || '?' });
  }
  function getMedia(video) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return Promise.reject(new Error(mediaError(null, video)));
    var a = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    var v = video ? { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' } : false;
    return navigator.mediaDevices.getUserMedia({ audio: a, video: v }).catch(function (e) {
      if (video && (e.name === 'NotFoundError' || e.name === 'NotReadableError' || e.name === 'OverconstrainedError')) {
        HK.toast(T('Keine Kamera verfügbar – Anruf nur mit Ton.'));
        return navigator.mediaDevices.getUserMedia({ audio: a, video: false });
      }
      throw new Error(mediaError(e, video));
    });
  }

  // getMedia mit Hinweis, wenn die Freigabe-Abfrage des Browsers offen bleibt (Safari fragt oft erst nach dem Klick),
  // und mit Frist (3403): haengt getUserMedia (Tonkarte/Treiber), bliebe das Fenster ewig bei "Bitte erlauben", der Anruf
  // wurde nie angekuendigt und C blieb gesetzt ("Du telefonierst gerade schon"). Nach MEDIA_FRIST.ms ohne Antwort Abbruch
  // mit Meldung (fail/finish raeumen C auf). Steht die Berechtigung noch auf "prompt" bzw. ist sie nicht abfragbar
  // (Firefox/Safari kennen 'microphone' nicht), liest die Person womoeglich noch den Dialog: dann bis MEDIA_FRIST.prompt.
  // Kommt der Stream nach der Frist doch noch, werden seine Spuren sofort gestoppt (Mikrofon nicht offen lassen).
  // Absage im Browser-Dialog (Fehler vor der Frist) laeuft unveraendert ueber mediaError.
  var MEDIA_FRIST = { ms: 15000, prompt: 60000 };   // window.HKCalls.mediaFrist ueberschreibt (Tests)
  function mediaFrist() { var o = window.HKCalls && window.HKCalls.mediaFrist; return { ms: (o && o.ms) || MEDIA_FRIST.ms, prompt: (o && o.prompt) || MEDIA_FRIST.prompt }; }
  function permOffen(video) {   // true = noch nicht entschieden oder unbekannt (Dialog koennte offen sein)
    var names = video ? ['microphone', 'camera'] : ['microphone'];
    if (!navigator.permissions || !navigator.permissions.query) return Promise.resolve(true);
    return Promise.all(names.map(function (n) {
      return navigator.permissions.query({ name: n }).then(function (r) { return r.state; }, function () { return 'unknown'; });
    })).then(function (st) { return st.some(function (x) { return x !== 'granted'; }); }, function () { return true; });
  }
  function mediaHint(c, video) {
    return new Promise(function (resolve, reject) {
      var done = false, t0 = Date.now(), F = mediaFrist(), tF = null;
      var t = setTimeout(function () {
        if (!done && live(c) && !c.local) status(c, video ? T('Bitte Kamera und Mikrofon im Browser erlauben – die Abfrage steht oben bzw. neben der Adresse.')
          : T('Bitte das Mikrofon im Browser erlauben – die Abfrage steht oben bzw. neben der Adresse.'));
      }, 2500);
      function abbruch() {
        if (done) return;
        done = true; clearTimeout(t);
        reject(new Error(T('Mikrofon bzw. Kamera haben nicht rechtzeitig geantwortet – bitte noch einmal versuchen.')));
      }
      tF = setTimeout(function () {
        if (done) return;
        permOffen(video).then(function (offen) {
          if (done) return;
          var rest = F.prompt - (Date.now() - t0);
          if (offen && rest > 0) tF = setTimeout(abbruch, rest); else abbruch();
        });
      }, F.ms);
      getMedia(video).then(function (s) {
        if (done) { s.getTracks().forEach(function (x) { x.stop(); }); return; }   // zu spaet: nichts offen lassen
        done = true; clearTimeout(t); clearTimeout(tF); resolve(s);
      }, function (e) {
        if (done) return;
        done = true; clearTimeout(t); clearTimeout(tF); reject(e);
      });
    });
  }

  // --- Anruf-Objekt ----------------------------------------------------------------------------------------------
  function newCall(o) {
    return Object.assign({ id: null, chat_id: null, role: 'caller', media: 'audio', peer: {}, peerDevs: {}, peerDevice: null,
      pc: null, local: null, cam: null, screen: null, remote: new MediaStream(), mic: true, seen: {}, early: [], remoteIce: [],
      outIce: [], outT: null, ready: false, connected: false, verified: false, path: '', fps: [], t0: 0, alive: null, statsT: null,
      ending: false, remoteState: { mic: true, cam: false, screen: false, pip: false, want: 'large', path: '' }, ui: null,
      // 2.4 (saga-call v3)
      peerCaps: [], established: false, n: 0, remoteN: 0, makingOffer: false, ignoreOffer: false, restarts: 0, restarting: false,
      lastUf: null, oldUf: {}, net: '', pip: false, pipWin: null, wantSent: 'large', rates: {}, sent: {},
      // 2.4 E3: eigene Transceiver (Ton, Kamera, Bildschirm), Betriebsart des Teilens ('track' = B, 'replace' = A),
      // Rollen der m-Zeilen beim Gegenueber (mid -> mic|cam|screen), Fernspuren je mid, Ansicht getauscht
      micTr: null, camTr: null, scrTr: null, scrStream: null, scrMode: '', mix: null, peerTracks: {}, rmid: {}, swap: false,
      shareStarts: 0,
      // 2.4 E4/E5: Raum - weitere Verbindungen (Geraet -> Link), Endpunkte laut Server, Art, Begleitgeraet, Uebernahme,
      // Signale unbekannter Geraete (bis ihr Link steht), Schluessel je Person, Mitglieder (Gruppe)
      room: null, links: {}, legs: [], kind: 'dm', companion: false, ho: null, pend: {}, keysBy: {}, members: null, tile: null, gone: false,
      spkOut: true, level: 0 }, o);
  }
  // Felder des Raums, die ein Link beim Raum liest und schreibt (alles andere hat jeder Link selbst)
  var SHARED = ['id', 'chat_id', 'media', 'v2', 'local', 'cam', 'screen', 'scrStream', 'mix', 'mic', 'pip', 'pipWin', 'pipUi', 'ui', 'done',
    'ending', 'ready', 'alive', 'statsT', 'wantSent', 'shareStarts', 'seen', 'early', 'call', 'kind', 'companion', 'legs', 'links',
    'ho', 'pend', 'keysBy', 'members', 'spkOut', 'camPaused'];
  // hold: noch nicht in R.links eintragen (2433: incoming() traegt erst bei einem Angebot ein)
  function newLink(R, dev, peer, hold) {
    var L = newCall({ room: R, peerDevice: dev, role: 'caller', peer: peer || {} });
    SHARED.forEach(function (k) {
      delete L[k];
      Object.defineProperty(L, k, { get: function () { return R[k]; }, set: function (v) { R[k] = v; }, enumerable: true });
    });
    if (!hold) R.links[dev] = L;
    return L;
  }
  function roomOf(c) { return c && c.room ? c.room : c; }
  // Gehoert c (Raum oder Link) zum laufenden Anruf?
  function live(c) { return !!C && !!c && (c === C || c.room === C) && !c.gone; }
  // Verbindungen des Raums: der Raum selbst (wenn er eine hat) und alle Links
  function links(R) {
    R = roomOf(R); if (!R) return [];
    var o = R.pc && !R.gone ? [R] : [];
    Object.keys(R.links || {}).forEach(function (k) { var L = R.links[k]; if (L && !L.gone) o.push(L); });
    return o;
  }
  function linkOf(R, dev) { R = roomOf(R); return R.peerDevice === dev && !R.gone ? R : (R.links || {})[dev] || null; }
  function each(c, fn) { links(c).forEach(fn); }
  // Endpunkte im Raum (fuer Mesh-Bitraten): eigene Verbindungen + ich
  function endpoints(c) { var R = roomOf(c); return Math.max(2, links(R).length + 1); }
  // "Stille" Verbindung: eigenes Geraet bzw. Begleitgeraet ohne Ton, Kamera und Bildschirm - braucht keine eigene Kachel
  function quiet(L) {
    var x = legOf(roomOf(L), L.peerDevice), rs = L.remoteState || {};
    if (rs.cam || rs.screen) return false;
    return !!(L.peer && L.peer.me) || (!!x && x.role === 'companion' && (!L.gotState || rs.mic === false));
  }
  function shown(R) { return links(R).filter(function (L) { return !quiet(L); }); }
  // Meeting-Ansicht: Gruppenanruf oder 1:1 mit mehr als Gegenueber + eigenem Bild (2.5: Personen ueber `who`
  // zusammengefasst - ein stilles Begleitgeraet bleibt Einzelansicht, ein teilendes macht Praesentation)
  function meshView(R) { R = roomOf(R); return !!R && (R.kind === 'group' || (MT ? meetOn(R) : shown(R).length >= 2)); }
  function myDev() { return bridge().device(); }
  function X() { return bridge().crypto(); }
  // 2.3: Gegenueber auf einem anderen Server (c.v2): saga-call/v2 mit foederierten Handles statt Benutzernamen
  function me(c) { return c.v2 ? bridge().myHandle() : bridge().me(); }
  function them(c) { return c.v2 ? c.peer.handle : c.peer.username; }
  // Schluessel einer Person (geprueft: Geraete-Zertifikate vom Identitaetsschluessel, TOFU wie im Chat), je Raum
  // zwischengespeichert - mehrere Geraete derselben Person (Begleitgeraet, Uebernahme) brauchen sie nur einmal
  // Foederiert (v2): Personen anderer Server ueber die geprueften Fremd-Schluessel, eigene und lokale wie im Chat
  function keysOf(c, p, fresh) {
    var v2 = !!(c.v2 && p.handle && !p.local && !p.me);
    var R = roomOf(c), k = (v2 ? 'h:' + p.handle : 'u:' + p.username);
    if (!R.keysBy) R.keysBy = {};
    if (!fresh && R.keysBy[k]) return R.keysBy[k];
    var pr = v2 ? bridge().peerKeysV2(p.handle, p.name) : bridge().peerKeys(p.username, p.name);
    R.keysBy[k] = pr.catch(function (e) { delete R.keysBy[k]; throw e; });
    return R.keysBy[k];
  }
  function peerKeys(c, fresh) {
    if (!fresh && c._keys) return c._keys;
    c._keys = keysOf(c, c.peer, fresh).then(function (k) {
      c.peerDevs = {}; k.devices.forEach(function (d) { c.peerDevs[d.id] = d; }); return k;
    }, function (e) { c._keys = null; throw e; });
    return c._keys;
  }
  function seal(c, toDev, body) {
    var d = myDev(), pd = c.peerDevs[toDev];
    if (c.v2) return X().sealSignalV2({ call_id: c.id, from_handle: me(c), from_device: d.id, sign_sk: d.sign_sk, to_handle: them(c),
                                        to_device: toDev, to_pk: pd.enc_pk, body: body });
    return X().sealSignal({ call_id: c.id, from_uid: bridge().me(), from_device: d.id, sign_sk: d.sign_sk, to_uid: c.peer.username,
                            to_device: toDev, to_pk: pd.enc_pk, body: body });
  }
  // body: Text oder Funktion(geraet) -> Text (2.4: je Zielgeraet eigenes pc)
  function sealAll(c, devs, body) { var out = {}; devs.forEach(function (id) { out[id] = seal(c, id, typeof body === 'function' ? body(id) : body); }); return out; }
  // 2.4: Kennung der PeerConnection = sortiertes Paar der beiden Geraete-IDs; hoeflich ist die groessere device_id
  function pair(a, b) { return a < b ? a + ':' + b : b + ':' + a; }
  // Der Anrufer legt die Kennung fest (je Zielgeraet das sortierte Paar), der Angerufene uebernimmt sie aus dem Angebot
  function pcId(c) { return c.pcFixed || (c.peerDevice ? pair(myDev().id, c.peerDevice) : ''); }
  function polite(c) { return myDev().id > c.peerDevice; }
  function peerCan(c, cap) { return (c.peerCaps || []).indexOf(cap) >= 0; }
  function canReneg(c) { return peerCan(c, 'reneg') && myCaps().indexOf('reneg') >= 0; }    // beide Seiten muessen reneg melden
  // Betriebsart B (zweite Videospur) nur, wenn beide Seiten reneg UND screen2 melden
  function canScreen2(c) { return canReneg(c) && peerCan(c, 'screen2') && myCaps().indexOf('screen2') >= 0; }
  function capsOf(b) { return Array.isArray(b && b.caps) ? b.caps.filter(function (x) { return typeof x === 'string'; }).slice(0, 16) : []; }
  function targets(c) { return c.peerDevice ? [c.peerDevice] : Object.keys(c.peerDevs); }
  // Signal oeffnen + pruefen -> Objekt oder null (wirft nicht). Unbekanntes Geraet: Schluessel einmal neu holen.
  function openSig(c, s) {
    var d = myDev();
    var go = function () {
      var pd = c.peerDevs[s.from_device]; if (!pd) return null;
      var o = c.v2 ? X().openSignalV2(s.sealed, d.enc_pk, d.enc_sk) : X().openSignal(s.sealed, d.enc_pk, d.enc_sk);
      var ok = c.v2 ? X().verifySignalV2({ call_id: c.id, from_handle: them(c), from_device: s.from_device, to_handle: me(c), to_device: d.id, body: o.body }, o.sig, pd.sign_pk)
        : X().verifySignal({ call_id: c.id, from_uid: c.peer.username, from_device: s.from_device, to_uid: bridge().me(), to_device: d.id, body: o.body }, o.sig, pd.sign_pk);
      if (!ok) return null;
      var b = JSON.parse(o.body); b._from = s.from_device; return b;
    };
    return Promise.resolve().then(function () {
      if (c.peerDevs[s.from_device]) return go();
      return peerKeys(c, true).then(go);
    }).catch(function () { return null; });
  }
  function sendSignal(c, body, rateTry, stateN) {
    if (!c.id || c.ending) return Promise.resolve();
    var devs = targets(c); if (!devs.length) return Promise.resolve();
    rateTry = rateTry || 0;
    if (!rateTry) c.sent[body.t] = (c.sent[body.t] || 0) + 1;
    var me_ = myDev().id;
    // 2437: ein neuer state ersetzt einen wegen 429 wartenden, auch eine spaete 429 fuer einen aelteren (Nummer je Sendung;
    // die Liste der Ziele ist im 1:1/Mesh je Verbindung eine)
    if (body.t === 'state' && !rateTry) stateN = c.stateN = (c.stateN || 0) + 1;
    return api('POST', '/api/calls/' + c.id + '/signal', { device: me_, signals: sealAll(c, devs, function (id) {
      return JSON.stringify(Object.assign({}, body, { pc: c.pcFixed || pair(me_, id) }));
    }) }).catch(function (e) {
      if (e.status === 409) remoteEnded(c, { reason: 'gone' });
      else if (e.status === 403 && e.data && e.data.code === 'mfa_setup_required') { if (c.rateQ) c.rateQ.halt(); }   // 2777
      else if (e.status === 429 && body.t === 'state' && c.stateN === stateN) {
        // horn.js wird im 1:1 nicht vorab geladen - fuer die Wiederholung nachladen (Fehler: nicht wiederholen)
        hornScript(HORN_LOGIC, function () { return !!window.SagaHorn; }).then(function () {
          var L = window.SagaHorn; if (!L || c.ending || c.stateN !== stateN) return;
          rateRetry(L, c.rateQ || (c.rateQ = new L.RateQueue()), { '*': JSON.stringify(body) }, e, rateTry, 0,
                    function () { return !c.ending && !!c.id && c.stateN === stateN; },
                    function () { return ['*']; }, '', function () { sendSignal(c, body, rateTry + 1, stateN); });
        }).catch(function () {});
      }
    });
  }
  function flushIce(c) {
    clearTimeout(c.outT); c.outT = null;
    if (!c.id || !c.ready || !c.outIce.length) return;
    var list = c.outIce.splice(0, 40);
    sendSignal(c, { t: 'ice', c: list });
    if (c.outIce.length) flushIce(c);
  }
  function makePC(c) {
    var pc = new RTCPeerConnection({ iceServers: cfg.ice_servers || [], iceTransportPolicy: cfg.relay_only ? 'relay' : 'all', bundlePolicy: 'max-bundle' });
    pc.onicecandidate = function (e) {
      if (!e.candidate || !e.candidate.candidate) return;
      iceCount(c, 'iceOut', e.candidate.candidate);
      c.outIce.push(e.candidate.toJSON ? e.candidate.toJSON() : { candidate: e.candidate.candidate, sdpMid: e.candidate.sdpMid, sdpMLineIndex: e.candidate.sdpMLineIndex });
      if (!c.outT) c.outT = setTimeout(function () { flushIce(c); }, 120);
    };
    pc.ontrack = function (e) {
      var t = e.track;
      if (e.transceiver && e.transceiver.mid != null) c.rmid[t.id] = String(e.transceiver.mid);    // E3: Rolle ueber die mid
      // ontrack kann mehrfach und in beliebiger Reihenfolge kommen (Ton nach Bild, neue Spur nach Neuverhandlung):
      // beendete Spuren derselben Art raus, neue rein - die Wiedergabe-Elemente bekommen danach eigene Streams (bindRemote)
      c.remote.getTracks().forEach(function (o) { if (o !== t && o.kind === t.kind && o.readyState === 'ended') c.remote.removeTrack(o); });
      if (c.remote.getTracks().indexOf(t) < 0) c.remote.addTrack(t);
      t.onunmute = function () { bindRemote(c); drawMedia(c); };
      t.onmute = function () { drawMedia(c); };
      t.onended = function () { bindRemote(c); drawMedia(c); };
      bindRemote(c);
      drawMedia(c);
    };
    pc.onconnectionstatechange = function () { onConn(c); };
    pc.oniceconnectionstatechange = function () {
      onConn(c);              // auch neuere Browser: nach einem ICE-Restart bleibt connectionState oft "connected"
    };
    // 2.4: Neuverhandlung (Perfect Negotiation) erst nach dem ersten Angebot/Antwort und nur mit einer 2.4-Gegenstelle
    pc.onnegotiationneeded = function () { if (live(c) && c.established && canReneg(c) && !c.done) offerNow(c); };
    return pc;
  }
  function addLocal(c, pc, fromOffer) {
    var a = c.local.getAudioTracks()[0] || null, v = c.local.getVideoTracks()[0] || null;
    c.cam = v;
    drawCtl(c);                                        // Kamera-Knopf: beim Klingeln ohne Kamera gezeichnet (Bughunt 2)
    if (v && c === roomOf(c)) drawMedia(c);            // Eigenbild sofort (Web-Runde 2: Angerufene sah es erst nach ~2 min)
    if (a) a.enabled = c.mic;                          // Mikrofon wirklich senden (Stumm-Zustand gilt von Anfang an)
    if (!fromOffer) {
      c.micTr = pc.addTransceiver(a || 'audio', { direction: 'sendrecv', streams: [c.local] });
      c.camTr = pc.addTransceiver(v || 'video', { direction: 'sendrecv', streams: [c.local] });    // immer: Kamera/Bildschirm spaeter ohne neues Angebot
      return;
    }
    // Antwort: Spuren erst fertig einsetzen, dann createAnswer (nicht jeder Browser reiht replaceTrack in die
    // Operationskette ein - sonst kann die Antwort ohne Ton-Spur entstehen)
    var wait = [];
    pc.getTransceivers().forEach(function (tr) {
      var kind = tr.receiver && tr.receiver.track && tr.receiver.track.kind;
      // Erstes Angebot: eine Ton- und eine Video-m-Zeile (weitere, z. B. ein Bildschirm einer spaeteren Fassung, nur empfangen)
      if (kind === 'audio' && c.micTr || kind === 'video' && c.camTr) { tr.direction = 'recvonly'; return; }
      if (kind === 'audio') c.micTr = tr; else if (kind === 'video') c.camTr = tr;
      tr.direction = 'sendrecv';
      if (kind === 'audio' && a) wait.push(tr.sender.replaceTrack(a));
      if (kind === 'video') { if (v) wait.push(tr.sender.replaceTrack(v)); tr.sender.setStreams && tr.sender.setStreams(c.local); }
      if (kind === 'audio' && tr.sender.setStreams) tr.sender.setStreams(c.local);
    });
    return Promise.all(wait);
  }
  function videoSender(c) {
    if (c.camTr) return c.camTr.sender;
    var s = null; c.pc.getTransceivers().forEach(function (tr) { if (!s && tr.receiver.track && tr.receiver.track.kind === 'video') s = tr.sender; });
    return s;
  }
  function audioSender(c) {
    if (c.micTr) return c.micTr.sender;
    var s = null; c.pc.getTransceivers().forEach(function (tr) { if (!s && tr.receiver.track && tr.receiver.track.kind === 'audio') s = tr.sender; });
    return s;
  }
  // --- 2.4 E3: Rollen der m-Zeilen (Vertrag docs/APP-API.md "Bildschirm v2") -------------------------------------------
  // tracks = {mid: "mic"|"cam"|"screen"} fuer die eigenen Transceiver (feste Rolle je m-Zeile), msid = {mid: Stream-ID}
  function myTracks(c) {
    var o = {}, m = {};
    [[c.micTr, 'mic', c.local], [c.camTr, 'cam', c.local], [c.scrTr, 'screen', c.scrStream]].forEach(function (x) {
      if (!x[0] || x[0].mid == null) return;
      o[x[0].mid] = x[1];
      if (x[2]) m[x[0].mid] = x[2].id;
    });
    return { tracks: o, msid: m };
  }
  // mid, auf der gerade der eigene Bildschirm laeuft (B: eigene m-Zeile, A: die Kamera-m-Zeile) - sonst null
  function myScreenMid(c) {
    if (!c.screen) return null;
    var tr = c.scrMode === 'track' ? c.scrTr : c.camTr;
    return tr && tr.mid != null ? String(tr.mid) : null;
  }
  var ROLES = ['mic', 'cam', 'screen'];
  function tracksOf(x) {
    var o = {}, n = 0;
    if (!x || typeof x !== 'object' || Array.isArray(x)) return o;
    Object.keys(x).forEach(function (k) { if (n < 8 && /^[A-Za-z0-9_-]{1,16}$/.test(k) && ROLES.indexOf(x[k]) >= 0) { o[k] = x[k]; n++; } });
    return o;
  }
  // Fernspuren: welche Videospur ist Kamera, welche Bildschirm? Massgeblich ist state.screen_mid (bzw. die Rolle "screen"
  // der m-Zeile); ohne Angaben (2.3/E0, Betriebsart A) ist die einzige Videospur bei screen=true der Bildschirm.
  function remoteVideo(c) {
    var vids = c.remote.getVideoTracks().filter(function (t) { return t.readyState === 'live'; });
    var byMid = {}; vids.forEach(function (t) { var m = c.rmid[t.id]; if (m != null) byMid[m] = t; });
    var camMid = null;
    Object.keys(c.peerTracks).forEach(function (m) { if (c.peerTracks[m] === 'cam' && camMid == null) camMid = m; });
    if (camMid == null && c.pc) {                                  // ohne Rollen: erste Video-m-Zeile = Kamera
      c.pc.getTransceivers().some(function (tr) { if (tr.receiver.track && tr.receiver.track.kind === 'video' && tr.mid != null) { camMid = String(tr.mid); return true; } return false; });
    }
    var cam = camMid != null && byMid[camMid] ? byMid[camMid] : (vids.length && !Object.keys(byMid).length ? vids[0] : null);
    var rs = c.remoteState, scr = null;
    if (rs.screen) {
      if (rs.screenMid != null && byMid[rs.screenMid]) scr = byMid[rs.screenMid];
      else if (rs.screenMid == null) { scr = cam; cam = null; }        // Betriebsart A: Bildschirm statt Kamera
      if (scr === cam) cam = null;
    }
    var on = function (t) { return t && !t.muted ? t : null; };
    return { cam: rs.screen && rs.screenMid == null ? null : on(cam), screen: on(scr), camAny: cam, screenAny: scr };
  }
  function remoteUfrag(c) {
    var d = c.pc && c.pc.remoteDescription, m = d && /a=ice-ufrag:(\S+)/.exec(d.sdp || '');
    return m ? m[1] : null;
  }
  // Kandidaten erst anwenden, wenn die passende Beschreibung (ice-ufrag) gesetzt ist: nach einem ICE-Restart kommen neue
  // Kandidaten oft vor der neuen Antwort an; Kandidaten alter Generationen fallen weg
  function applyRemoteIce(c) {
    if (!c.pc || !c.pc.remoteDescription) return;
    var uf = remoteUfrag(c), keep = [];
    if (c.lastUf && uf && c.lastUf !== uf) c.oldUf[c.lastUf] = true;
    c.lastUf = uf;
    c.remoteIce.splice(0).forEach(function (x) {
      if (x.usernameFragment && uf && x.usernameFragment !== uf) { if (!c.oldUf[x.usernameFragment]) keep.push(x); return; }
      c.pc.addIceCandidate(x).catch(function () { /* veraltet/ungueltig */ });
    });
    c.remoteIce = keep.slice(-120);
  }
  // Unbekannte Typen ("t") werden ignoriert - so koennen spaetere Fassungen neue Nachrichten schicken (Vertrag v3).
  // 2.6 (Bugs-DB 2263): auch die reservierten dtmf/svc-join - still, vor jeder Auswertung (kein Fehler, keine Anzeige,
  // kein Zustand, keine Uebernahme, kein bye). MESH_SIG = SagaHorn.SIG.mesh (horn.js laedt nur im Knoten-Anruf;
  // tests/horn_logik.js prueft, dass beide Listen gleich sind)
  var MESH_SIG = ['offer', 'answer', 'ice', 'state', 'bye'];
  function handle(c, b) {
    if (!b) { securityFail(c); return; }
    if (typeof b.t !== 'string' || MESH_SIG.indexOf(b.t) < 0) return;
    if (b.t === 'state' && b.ready && b.replaces === myDev().id && c.peer && c.peer.me) { handoverOut(roomOf(c), b._from); return; }
    if (b.pc && c.peerDevice && b.pc !== pcId(c)) return;            // andere PeerConnection (Mehrgeraete/Mesh ab E4)
    if (b.t === 'ice') { (Array.isArray(b.c) ? b.c : []).slice(0, 60).forEach(function (x) { if (x && x.candidate) { c.remoteIce.push(x); iceCount(c, 'iceIn', x.candidate); } }); applyRemoteIce(c); }
    else if (b.t === 'answer' && c.role === 'caller' && !c.pc.remoteDescription) {
      if (c.peerDevice && b._from !== c.peerDevice) return;
      if (!fpOk(b)) { securityFail(c); return; }
      c.peerDevice = b._from;                          // ab jetzt Signale nur noch an das annehmende Geraet
      c.fps = X().sdpFingerprints(b.sdp);
      c.peerCaps = capsOf(b); peerTracksIn(c, b);
      c.pc.setRemoteDescription({ type: 'answer', sdp: b.sdp }).then(function () { c.established = true; applyRemoteIce(c); }).catch(function (e) { fail(c, T('Verbindung nicht aufgebaut: {err}', { err: e.message })); });
    } else if (b.t === 'offer' && c.established && b._from === c.peerDevice) reOffer(c, b);
    else if (b.t === 'offer' && !c.established && !c.pc && b._from === c.peerDevice) acceptOffer(c, b);
    else if (b.t === 'answer' && c.established && b._from === c.peerDevice) reAnswer(c, b);
    else if (b.t === 'state') {
      var w = b.want && typeof b.want === 'object' && ['off', 'small', 'large'].indexOf(b.want.video) >= 0 ? b.want.video : 'large';
      var sm = typeof b.screen_mid === 'string' && /^[A-Za-z0-9_-]{1,16}$/.test(b.screen_mid) ? b.screen_mid : null;
      c.remoteState = { mic: b.mic !== false, cam: !!b.cam, screen: !!b.screen, pip: !!b.pip, want: w,
                        path: PATHS.indexOf(b.path) >= 0 ? b.path : '', screenMid: b.screen ? sm : null, audio: !!b.screen_audio,
                        spk: typeof b.spk === 'boolean' ? b.spk : null };
      // 2.5 (§4.3): ein eigenes Begleitgeraet hat Mikrofon/Ton hier uebernommen -> stumm, Ton aus
      if (b.ask_mute === true && c.peer && c.peer.me) {
        var R0 = roomOf(c), x0 = legOf(R0, c.peerDevice);
        if (R0.mic) setMic(R0, false);
        if (R0.spkOut) setSpk(R0, false);
        HK.toast(T('Stumm, weil {dev} übernommen hat', { dev: (x0 && x0.dev_name) || T('anderes Gerät') }), null, null, 6000);
      }
      peerTracksIn(c, b);
      c.gotState = true;
      drawTiles(roomOf(c));                                            // 2.5: Teilen/Begleitgeraet -> ggf. Meeting-Ansicht
      bindRemote(c); drawMedia(c); drawInfo(c); applyRates(c);
    } else if (b.t === 'bye' && c.established && b._from === c.peerDevice) {
      if (links(c).length > 1 || roomOf(c).kind === 'group') dropLink(c, '');          // 2.4: nur dieses Geraet geht
      else remoteEnded(c, { reason: 'hangup' });
    }
  }
  function peerTracksIn(c, b) {
    var t = tracksOf(b && b.tracks);
    if (Object.keys(t).length) c.peerTracks = t;
  }
  // --- 2.4: Neuverhandlung ("Perfect Negotiation") und ICE-Restart ------------------------------------------------------
  function sdpBody(c, t, sdp, n) {
    var o = { t: t, sdp: sdp, fp: X().sdpFingerprints(sdp), n: n, caps: myCaps(), media: c.media };
    if (myCaps().indexOf('screen2') >= 0) { var m = myTracks(c); o.tracks = m.tracks; o.msid = m.msid; }    // E3: Rolle je m-Zeile
    return o;
  }
  // Eigenes Angebot waehrend des Gespraechs (negotiationneeded, ICE-Restart). setLocalDescription() ohne Argument erzeugt
  // das passende Angebot (inkl. iceRestart nach restartIce())
  function offerNow(c, restart) {
    var pc = c.pc;
    c.makingOffer = true;
    var p = restart && !pc.restartIce ? pc.createOffer({ iceRestart: true }).then(function (o) { return pc.setLocalDescription(o); }) : pc.setLocalDescription();
    return p.then(function () {
      if (!live(c) || pc.signalingState !== 'have-local-offer') return;
      c.n += 1;
      return sendSignal(c, Object.assign(sdpBody(c, 'offer', pc.localDescription.sdp, c.n), c.restarting ? { restart: true } : {})).then(function () {
        if (c.stateDue) { c.stateDue = false; stateOut(c); }            // E3: Zustand (screen_mid) erst, wenn die mid feststeht
      });
    }).catch(function () { /* naechster Versuch beim naechsten Anlass */ }).then(function () { c.makingOffer = false; });
  }
  function sameFp(c, b) { return fpOk(b) && JSON.stringify(X().sdpFingerprints(b.sdp)) === JSON.stringify(c.fps.slice().sort()); }
  function reOffer(c, b) {
    var pc = c.pc;
    if (typeof b.n !== 'number' || b.n <= c.remoteN) return;           // alt oder doppelt
    var collision = c.makingOffer || pc.signalingState !== 'stable';
    c.ignoreOffer = !polite(c) && collision;
    if (c.ignoreOffer) return;                                         // unhoeflich: eigenes Angebot gewinnt
    // Der DTLS-Schluessel bleibt fuer die ganze Verbindung gleich: ein anderer Fingerabdruck waere ein Angriff
    if (!sameFp(c, b)) { securityFail(c); return; }
    c.remoteN = b.n;
    if (capsOf(b).length) c.peerCaps = capsOf(b);
    peerTracksIn(c, b);
    pc.setRemoteDescription({ type: 'offer', sdp: b.sdp }).then(function () {          // bei Kollision: implizites Rollback
      applyRemoteIce(c);
      return pc.setLocalDescription();
    }).then(function () {
      if (!live(c)) return;
      return sendSignal(c, sdpBody(c, 'answer', pc.localDescription.sdp, b.n)).then(function () { settled(c); });
    }).catch(function () { /* Gegenueber versucht es erneut (ICE-Restart) */ });
  }
  function reAnswer(c, b) {
    var pc = c.pc;
    if (pc.signalingState !== 'have-local-offer' || b.n !== c.n) return;   // Antwort auf ein ueberholtes Angebot
    if (!sameFp(c, b)) { securityFail(c); return; }
    peerTracksIn(c, b);
    pc.setRemoteDescription({ type: 'answer', sdp: b.sdp }).then(function () { applyRemoteIce(c); settled(c); }).catch(function () {});
  }
  // Neuverhandlung abgeschlossen: steht ICE schon (Restart ohne Unterbrechung), gilt der Neuaufbau als fertig
  function settled(c) {
    var x = c.pc && c.pc.iceConnectionState;
    if (live(c) && c.pc.signalingState === 'stable' && (x === 'connected' || x === 'completed')) onConn(c);
  }
  // ICE neu aushandeln (Netzwechsel WLAN <-> LTE, Verbindung weg). Nur mit einer 2.4-Gegenstelle; sonst wie bisher.
  // Hoechstens RESTART_MAX Versuche je Abbruch (zurueckgesetzt, sobald die Verbindung wieder steht); kommt sie nach
  // FAIL_S Sekunden nicht wieder, endet der Anruf wie bisher
  function restartIce(c) {
    if (!c || !live(c) || !c.pc || c.done || !c.established || !canReneg(c)) return false;
    if (c.restarting && Date.now() - c.restartAt < 6000) return true;
    if (c.tries >= RESTART_MAX) return false;
    c.restarting = true; c.restartAt = Date.now(); c.restarts += 1; c.tries = (c.tries || 0) + 1;
    status(c, T('Verbindung wird neu aufgebaut …'));
    if (!c.failT) c.failT = setTimeout(function () { c.failT = null; if (live(c) && c.restarting) iceFailed(c); }, FAIL_S * 1000);
    if (c.pc.restartIce) c.pc.restartIce();                       // -> negotiationneeded -> offerNow
    else offerNow(c, true);
    return true;
  }
  var netT = null;
  function netChanged() {
    // 2157: Knoten-Anruf im Wiederaufbau - das Netz ist wieder da: geplanten Versuch sofort statt nach dem Backoff
    // (nicht vor Ablauf eines Retry-After des Servers: 429 hat Vorrang, auch vor dem Netzwechsel)
    var R = C, H = R && R.horn;
    if (H && H.rcT && !H.switching && !((H.raUntil || 0) > Date.now()) && live(R) && !R.done) {
      clearTimeout(H.rcT); H.rcT = null;
      hornLog(H, null, 'netz da');
      hornAttempt(R, 'lost');
    }
    clearTimeout(netT);
    netT = setTimeout(function () { var c = C; if (c && !c.done) each(c, function (L) { if (L.connected) restartIce(L); }); }, 800);
  }
  window.addEventListener('online', netChanged);
  if (navigator.connection && navigator.connection.addEventListener) navigator.connection.addEventListener('change', netChanged);
  function fpOk(b) {
    var fp = X().sdpFingerprints(b.sdp);
    return fp.length > 0 && JSON.stringify(fp) === JSON.stringify((b.fp || []).slice().sort());
  }
  function signalIn(d) {   // (2.4: Reihenfolge je Geraet bleibt - die Signale kommen in seq-Folge an)
    var c = C;
    if (!c || d.call_id !== c.id || !bridge() || d.to_device !== myDev().id || c.seen[d.seq]) return;
    c.seen[d.seq] = true;
    if (!c.ready) { c.early.push(d); return; }
    sigRoute(c, d);
  }
  // 2.4: Signal an die passende Verbindung. 1:1 waehrend es klingelt: Antworten/Kandidaten aller Geraete des Gegenuebers
  // gehen an den Raum (wie bisher). Unbekanntes Geraet (Raum): merken und pruefen, ein Angebot legt eine Verbindung an.
  function sigRoute(R, d) {
    if (R.horn) { hornSig(R, d); return; }             // 2.5: Knoten-Anruf - nur fkey/fkey-ack
    var L = linkOf(R, d.from_device);
    if (!L && R.kind === 'dm' && R.role === 'caller' && R.pc && !R.peerDevice && !R.established && R.peerDevs[d.from_device]) L = R;
    if (L) { openSig(L, d).then(function (b) { if (live(L)) handle(L, b); }); return; }
    if (myCaps().indexOf('multi') < 0) return;
    var q = R.pend[d.from_device] = R.pend[d.from_device] || [];
    q.push(d); if (q.length > 80) q.shift();
    incoming(R, d.from_device);
  }

  // --- Anrufen -----------------------------------------------------------------------------------------------------
  // direct: 2.5 - nicht ueber den Knoten (Rueckfall nach 409 fallback)
  function start(chat, video, direct) {
    var b = bridge();
    if (!b) { HK.toast(T('Chats sind auf diesem Gerät noch nicht bereit.')); return; }
    if (C) { HK.toast(T('Du telefonierst gerade schon.')); return; }
    if (chat && chat.kind !== 'dm') {                  // 2.4 E5: Gruppen-, freie und Seiten-Chats
      var run = chat.call && chat.call.running;
      if (run && run.kind === 'group' && run.state !== 'ended') join(run.id, 'member', video);
      else startGroup(chat, video);
      return;
    }
    if (!chat || !chat.peer) return;
    if ((chat.v === 2 || chat.v === 3) && (chat.request || chat.readonly)) { HK.toast(T('Anrufe gehen erst, wenn beide die Unterhaltung angenommen haben.')); return; }
    if (!window.RTCPeerConnection) { HK.toast(T('Dieser Browser kann keine Anrufe (WebRTC fehlt).')); return; }
    // 2.5: "Alle Anrufe ueber Knoten" (horn_dm) - 1:1 als Raum-Anruf ueber einen Knoten; geht es nicht: direkt wie bisher
    // Horn-Fix: im foederierten Direkt-Chat auch ohne horn_dm hier (horn_dm_fed) - besteht der andere Server auf Knoten,
    // fuehrt er den Anruf; sonst antwortet der Server 409 fallback (off) und es geht direkt wie bisher
    var viaHorn = cfg && (cfg.horn_dm || (cfg.horn_dm_fed && chat.peer && chat.peer.handle));
    if (!direct && viaHorn && myCaps().indexOf('horn') >= 0 && myCaps().indexOf('multi') >= 0) { startGroup(chat, video, true, true); return; }
    var c = C = newCall({ chat_id: chat.id, role: 'caller', media: video ? 'video' : 'audio', peer: chat.peer, v2: (chat.v === 2 || chat.v === 3) });
    audioCtx();
    win(c); status(c, T('Kamera und Mikrofon …'));
    config(true).then(function () {
      if (!cfg.enabled) throw new Error(T('Anrufe sind auf diesem Server abgeschaltet.'));
      return peerKeys(c);
    }).then(function (k) {
      if (!k.devices.length) throw new Error(T('{name} hat Chats noch auf keinem Gerät eingerichtet – Anrufe gehen erst danach.', { name: c.peer.name }));
      return mediaHint(c, video);
    }).then(function (s) {
      if (!live(c)) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      c.local = s; c.media = s.getVideoTracks().length ? 'video' : 'audio'; drawMedia(c); sinkPick(c);
      c.pc = makePC(c); addLocal(c, c.pc, false);
      return c.pc.createOffer().then(function (o) { return c.pc.setLocalDescription(o); }).then(function () { return dial(c, false); });
    }).catch(function (e) { if (live(c)) fail(c, e.message); });
  }
  // 409 besetzt; 2.6 (waiting1, "Nicht nerven"): again = schon angeklopft - Text vom Server, sonst eigener
  function busyText(d, name) {
    if (d && d.again) return d.error || T('{name} telefoniert noch – du hast schon angeklopft.', { name: name || '?' });
    return T('Besetzt – {name} telefoniert gerade.', { name: name || '?' });
  }
  function dial(c, again) {
    status(c, T('Verbinde …'));
    c.id = c.id || X().hex(16);
    var sdp = c.pc.localDescription.sdp, me_ = myDev().id;
    c.n = 1;
    var body = function (id) { return JSON.stringify(Object.assign(sdpBody(c, 'offer', sdp, 1), { pc: pair(me_, id) })); };
    return api('POST', '/api/calls', { id: c.id, chat_id: c.chat_id, media: c.media, device: me_, signals: sealAll(c, Object.keys(c.peerDevs), body), caps: myCaps() })
      .then(function (r) {
        if (!live(c)) { api('POST', '/api/calls/' + c.id + '/end', { reason: 'hangup' }).catch(function () {}); return; }
        c.ready = true; c.call = r.call;
        c.waiting = !!(r.call && r.call.waiting);      // 2.6 (waiting1): das Gegenueber telefoniert - der Anruf klopft an
        status(c, c.waiting ? T('Klopft an …') : T('Klingelt …')); playTone('back'); ringOut(c);
        flushIce(c); aliveOn(c);
      }, function (e) {
        if (e.status === 409 && e.data && e.data.devices && !again) return peerKeys(c, true).then(function () { return dial(c, true); });
        if (e.status === 409 && e.data && e.data.busy) { c.id = null; finish(c, busyText(e.data, c.peer.name), 'busy'); return; }
        c.id = null; throw e;
      });
  }

  // --- Annehmen (Chat-Seite) ---------------------------------------------------------------------------------------
  function answer(id, video) {
    unring(id);
    if (C) { HK.toast(T('Du telefonierst gerade schon.')); return; }
    var c = C = newCall({ id: id, role: 'callee' });
    audioCtx();
    win(c); status(c, T('Verbinde …'));
    var dev = myDev().id, offer = null;
    config(true).then(function () {
      return api('GET', '/api/calls/' + id + '?device=' + q(dev));
    }).then(function (r) {
      c.call = r.call; c.chat_id = r.call.chat_id; c.media = r.call.media; c.peer = r.call.peer; c.v2 = r.call.v === 2; drawPeer(c);
      if (r.call.role !== 'callee' || r.call.state !== 'ringing') throw new Error(r.call.state === 'active' ? T('Der Anruf wurde auf einem anderen Gerät angenommen.') : T('Der Anruf ist schon beendet.'));
      r.signals.forEach(function (s) { c.seen[s.seq] = true; });
      return peerKeys(c).then(function () {
        return Promise.all(r.signals.map(function (s) { return openSig(c, s); }));
      });
    }).then(function (list) {
      if (list.some(function (b) { return !b; })) { securityFail(c); throw null; }
      list.forEach(function (b) {
        if (b._from !== c.call.caller_device) return;
        if (b.t === 'offer' && !offer) offer = b;
        else if (b.t === 'ice') (b.c || []).forEach(function (x) { if (x && x.candidate) c.remoteIce.push(x); });
      });
      if (!offer || !fpOk(offer)) { securityFail(c); throw null; }
      c.peerDevice = c.call.caller_device; c.fps = X().sdpFingerprints(offer.sdp);
      c.peerCaps = capsOf(offer); c.remoteN = typeof offer.n === 'number' ? offer.n : 1; peerTracksIn(c, offer);
      if (typeof offer.pc === 'string' && /^[0-9a-f:]{1,200}$/.test(offer.pc)) c.pcFixed = offer.pc;
      return mediaHint(c, video);
    }).then(function (s) {
      if (!live(c)) { s.getTracks().forEach(function (t) { t.stop(); }); throw null; }
      c.local = s; drawMedia(c); sinkPick(c);
      c.pc = makePC(c);
      return c.pc.setRemoteDescription({ type: 'offer', sdp: offer.sdp });
    }).then(function () {
      return addLocal(c, c.pc, true);
    }).then(function () {
      return c.pc.createAnswer();
    }).then(function (a) { return c.pc.setLocalDescription(a); }).then(function () {
      var sdp = c.pc.localDescription.sdp, body = JSON.stringify(Object.assign(sdpBody(c, 'answer', sdp, c.remoteN), { pc: pcId(c) }));
      var sig = {}; sig[c.peerDevice] = seal(c, c.peerDevice, body);
      return api('POST', '/api/calls/' + id + '/answer', { device: dev, signals: sig, caps: myCaps() });
    }).then(function () {
      if (!live(c)) return;
      c.ready = true; c.t0 = 0; c.established = true;
      status(c, T('Verbinde …'));
      applyRemoteIce(c); flushIce(c); aliveOn(c); stateOut(c);
      var early = c.early.splice(0);
      early.forEach(function (d) { openSig(c, d).then(function (b) { if (live(c)) handle(c, b); }); });
      c.connT = setTimeout(function () { if (live(c) && !c.connected) iceFailed(c); }, 30000);
    }).catch(function (e) {
      if (!live(c) || e === null) return;
      // 2.6 (Bugs-DB 2376): 409 busy = ich telefoniere schon (anderes Geraet/Tab) - Text des Servers
      var gone = e.status === 409 && !(e.data && e.data.busy);
      if (e.status === 409 && e.data && e.data.busy) c.id = null;   // kein /end: der Anruf klopft weiter an (wie dial)
      fail(c, gone ? T('Der Anruf ist schon beendet oder wurde auf einem anderen Gerät angenommen.') : e.message);
    });
  }

  // --- 2.4 E4/E5: Raum - beitreten, Mesh, Begleitgeraet, Uebernahme, Gruppen ---------------------------------------------
  // Vertrag: docs/APP-API.md "Anrufe: Mehrgeraete und Gruppen". Wer hinzukommt, bietet allen an (je Paar eine
  // PeerConnection); die anderen nehmen ohne Klingeln an, nachdem sie das Geraet gegen die signierte Geraeteliste seiner
  // Person geprueft haben. Der Server sieht keine SDP.
  var HO_S = 15;                                      // Uebernahme: so lange darf das neue Geraet brauchen (Konzept §5.3 c)
  function meName() { return bridge() ? bridge().me() : ''; }
  // Person eines Endpunkts (Teilnehmerliste des Servers) fuer Schluessel, Signatur und Anzeige
  function personOf(x) {
    var mine = !!x && x.who === meName();
    return { username: x.who, name: x.name || '', handle: mine ? (x.handle || (bridge() && bridge().myHandle()) || null) : x.handle || null,
             me: mine, local: mine || !x.host, host: x.host || '', avatar: x.avatar || null };
  }
  // Geraet der eigenen Person? (`me` aus der Liste des Servers bzw. derselbe Benutzername wie bisher im Code)
  function mineLeg(x) { return !!x && (x.me === true || (!!x.who && x.who === meName())); }
  function legOf(R, dev) { var o = null; ((R && R.legs) || []).forEach(function (x) { if (x.device === dev) o = x; }); return o; }
  function myLeg(R) { return bridge() ? legOf(R, myDev().id) : null; }
  // 2.5 Uebergabe (L1/L2): Beitrittsgeneration eines Endpunkts (Teilnehmerliste legs[].gen) - bedingtes /leave {by, gen}
  function genOf(R, dev) { var x = legOf(R, dev); return x && typeof x.gen === 'number' && x.gen > 0 ? x.gen : null; }
  function leaveBody(R, dev, reason, by) {
    var b = { device: dev }; if (reason) b.reason = reason; if (by) b.by = by;
    var g = genOf(R, dev); if (g !== null) b.gen = g;
    return b;
  }
  // Name des Chats zum Anruf - auch wenn gerade ein anderer Chat offen ist (Nr. 106: Kopf zeigte sonst "Gruppenanruf")
  function titleOf(cid) {
    var b = bridge(), c = b && b.cur();
    if (c && c.id === cid && (c.title || c.name)) return c.title || c.name;
    return (b && b.chatName && b.chatName(cid)) || '';   // auch freie Gruppe ohne Namen: Namen der Mitglieder wie in der Liste
  }
  // Rang 4 (volle Plaetze verstaendlich melden): jedes Geraet zaehlt, auch ein zweites zum Teilen; mine = ein weiteres
  // eigenes Geraet (Leiste "Anruf laeuft", Begleitgeraet) - Uebernehmen geht auch bei vollem Anruf (L4/E6)
  function blockText(b, n, mine) {
    return b === 'old' ? T('Dafür braucht jemand im Anruf Saga 2.4.')
      : b === 'full' ? (mine ? T('Alle {n} Plätze sind belegt – ein weiteres eigenes Gerät (z. B. zum Teilen) kann erst dazukommen, wenn jemand auflegt. „Hierher übernehmen“ geht trotzdem.', { n: n || '?' }) : T('Der Anruf ist voll – alle {n} Plätze sind belegt (jedes Gerät zählt, auch ein zweites zum Teilen). Erst wenn jemand auflegt, kann noch jemand dazukommen.', { n: n || '?' }))
      : b === 'ended' ? T('Der Anruf ist schon beendet.') : b === 'none' ? T('Der Anruf ist noch nicht angenommen.')
      : b === 'handover_busy' ? T('Ein anderes eigenes Gerät übernimmt den Anruf gerade – bitte kurz warten.') : T('Beitreten geht gerade nicht.');
  }
  // Teilnehmerliste uebernehmen (GET /api/calls/{id}, call.roster): Begleitgeraet ja/nein, Hinweise "ist hinzugekommen" /
  // "hat verlassen", Verbindungen zu Geraeten trennen, die nicht mehr dabei sind
  function rosterIn(R, legs, extra) {
    if (!Array.isArray(legs) || R.done) return;
    callT0(R, extra);
    // 2.4: rv = Stand der Liste - eine aeltere (kam nach einer neueren an) verwerfen
    var rv = extra && typeof extra.rv === 'number' ? extra.rv : null;
    if (rv !== null) { if (R.rv && rv < R.rv) return; R.rv = rv; }
    // 2.5 P10: Gruppenanruf ueber Servergrenzen ohne Knoten (ein Server kann keinen nutzen) - einmal klar sagen
    if (extra && extra.horn_mesh && !R.meshNote) { R.meshNote = true; HK.toast(extra.horn_mesh, null, null, 12000); }
    var old = {}; (R.legs || []).forEach(function (x) { old[x.device] = x; });
    var first = !R.legs, here = bridge() ? myDev().id : '', gone = (extra && extra.gone) || {};
    // 2.5 (Nr. 121): der fuehrende Server hat dieses Geraet ausgetragen (Notaus fuer Gjallarhorn-Knoten) - Medien sind weg,
    // also klar beenden statt mit eingefrorenem Bild und "guter Verbindung" weiterzulaufen
    if (here && gone[here] && !R.ending) {
      R.ending = true;
      finish(R, gone[here] === 'notaus' ? T('Du wurdest getrennt: Der Server des Anrufs hat den Notaus für Gjallarhorn-Knoten für deinen Server eingeschaltet.')
        : T('Du bist nicht mehr im Anruf.'), 'info');
      return;
    }
    // Dieses Geraet fehlt in der Liste, ein anderes eigenes ist dabei: es hat uebernommen und dieses abgemeldet
    if (here && R.inRoom && !R.ho && !R.ending && old[here] && !legs.some(function (x) { return x.device === here; })) {
      // R09: nur wenn das andere Geraet gerade die Fuehrung uebernommen hat (neu dabei bzw. vorher Begleitgeraet) - ein
      // Begleitgeraet, das Begleitgeraet bleibt, heisst nur: dieses Geraet ist kurz aus der Liste gefallen (Aussetzer)
      // 2.5 (Uebergabe): auch ein Geraet, das gerade uebernahm (handover) - kam state.ready nicht an bzw. bestand die eigene
      // Verbindung noch nicht, hat es dieses Geraet per /leave abgemeldet (Rueckfall); sonst lief es bis zum naechsten /alive weiter
      var other = legs.filter(function (x) {
        return x.me && x.device !== here && x.role !== 'companion' && (!old[x.device] || old[x.device].role === 'companion' || old[x.device].role === 'handover');
      })[0];
      if (other) {
        R.ending = true;
        finish(R, T('Anruf auf {dev} übernommen.', { dev: other.dev_name || T('anderes Gerät') }), 'info');
        return;
      }
    }
    R.legs = legs;
    if (extra && extra.limit) R.limit = extra.limit;
    if (extra && Array.isArray(extra.invites)) invIn(R, extra);   // 2.5 (L7): "Nicht dabei" (Anruf-Objekt)
    var mine = myLeg(R);
    if (mine) { R.inRoom = true; if (!R.ho && !R.took) R.companion = mine.role === 'companion'; if (mine.role !== 'companion') R.took = false; }
    var now = {};
    legs.forEach(function (x) {
      now[x.device] = true;
      if (!first && R.inRoom && !old[x.device] && x.device !== here)
        HK.toast(T('{name} ({dev}) ist hinzugekommen', { name: x.name || '?', dev: x.dev_name || T('Gerät') }));
    });
    Object.keys(old).forEach(function (d) {
      if (!now[d] && d !== here && R.inRoom) HK.toast(gone[d] === 'notaus'
        ? T('{name} ({dev}) wurde getrennt (Notaus für Gjallarhorn-Knoten)', { name: old[d].name || '?', dev: old[d].dev_name || T('Gerät') })
        : T('{name} ({dev}) hat den Anruf verlassen', { name: old[d].name || '?', dev: old[d].dev_name || T('Gerät') }));
    });
    links(R).forEach(function (L) { if (L.peerDevice && !now[L.peerDevice] && L.established) dropLink(L, ''); });
    if (R.pre) Object.keys(R.pre).forEach(function (d) { if (!now[d]) delete R.pre[d]; });   // 2433: gewartete Signale eines gegangenen Geraets verwerfen
    if (R.horn) { hornKeys(R); hornMap(R); var q0 = R.horn.X ? R.horn.q.splice(0) : []; q0.forEach(function (d) { hornSig(R, d); }); hornRunes(R); hornList(R); }
    if (R.horn) backCheck(R);                          // Bugs-DB 3141: jemand ist beigetreten - Freizeichen aus
    drawTiles(R); drawCtl(R); drawInfo(R);
  }
  // Verbindung zu einem Geraet trennen (hat den Anruf verlassen bzw. Fehler nur auf dieser Verbindung)
  function dropLink(L, msg) {
    var R = roomOf(L);
    if (R.ho && !R.ho.done && live(R)) hoDiag(R, 'drop', L);   // 2.5 (Bug 2126): waehrend einer Uebernahme (z. B. connT)
    clearTimeout(L.outT); clearTimeout(L.connT); clearTimeout(L.failT); clearTimeout(L.discT);
    try { if (L.pc) L.pc.close(); } catch (e) { /* schon zu */ }
    if (L.tile) { L.tile.box.remove(); L.tile = null; }
    if (L === R) {                                    // erste Verbindung des Raums (1:1): der Raum selbst bleibt bestehen
      Object.assign(R, { pc: null, peerDevice: null, established: false, connected: false, remote: new MediaStream(), micTr: null, camTr: null,
        scrTr: null, scrMode: '', rates: {}, peerTracks: {}, rmid: {}, pcFixed: null, remoteIce: [], outIce: [], gotState: false,
        remoteState: { mic: true, cam: false, screen: false, pip: false, want: 'large', path: '' } });
    } else { L.gone = true; if (R.links[L.peerDevice] === L) delete R.links[L.peerDevice]; }
    if (R.pre && L.peerDevice) delete R.pre[L.peerDevice];   // 2433
    if (msg) HK.toast(msg);
    if (!live(R)) return;
    if (R.ui) { R.ui.ra.srcObject = null; R.ui.rv.srcObject = null; R.ui.rv2.srcObject = null; }
    drawTiles(R); drawMedia(primary(R)); drawInfo(R); drawCtl(R);
    if (!links(R).length) status(R, R.kind === 'group' ? T('Warte auf die anderen …') : T('Verbinde …'));
  }
  // Signal eines Geraets ohne Verbindung: gehoert es zum Anruf (Liste des Servers) und zur Person (signierte Geraeteliste,
  // TOFU)? Dann oeffnen. 2.6 (Bugs-DB 2433): eine Verbindung legt erst ein Angebot an - vorher eingegangene Mesh-Signale
  // (ice, state) warten in R.pre auf das Angebot; dtmf/svc-join und Unbekanntes verfallen still (wie in handle()).
  // Das Angebot beantwortet handle() -> acceptOffer()
  function incoming(R, dev) {
    R.inc = R.inc || {}; R.bad = R.bad || {}; R.pre = R.pre || {};
    if (R.inc[dev] || R.bad[dev] || !R.ready || R.done) return;
    R.inc[dev] = true;
    var took = false, x0 = legOf(R, dev);
    var take = function () { var l = (R.pend[dev] || []).splice(0); delete R.pend[dev]; took = true; return l; };
    (x0 ? Promise.resolve(x0) : api('GET', '/api/calls/' + R.id + '?device=' + q(myDev().id)).then(function (r) {
      rosterIn(R, r.call.legs, r.call); return legOf(R, dev);
    })).then(function (x) {
      if (!x || !live(R)) return;
      var E = linkOf(R, dev);                          // inzwischen verbunden (eigenes Angebot, frueherer Lauf)
      if (E) return sigList(E, take());
      var L = newLink(R, dev, personOf(x), true);      // 2433: noch keine Verbindung im Raum
      L.role = 'callee';
      // 2.4 (Testrunde W9): Schluessel der Person sind je Raum zwischengespeichert - ein Geraet, das sie WAEHREND des Anrufs
      // gekoppelt hat (Hinzufuegen/Hierher uebernehmen), steht dort noch nicht: dann die Liste einmal neu holen
      return peerKeys(L).then(function () { return L.peerDevs[dev] ? null : peerKeys(L, true); }).then(function () {
        if (!L.peerDevs[dev]) {                        // Geister-Geraet: nicht in der signierten Liste der Person
          R.bad[dev] = true; delete R.pend[dev]; delete R.pre[dev];
          dropLink(L, T('Unbekanntes Gerät von {name} abgelehnt.', { name: x.name || '?' })); return;
        }
        return Promise.all(take().map(function (d) { return openSig(L, d); })).then(function (bs) {
          if (!live(R) || R.done) return;
          if (bs.some(function (b) { return !b; })) { delete R.pre[dev]; securityFail(L); return; }
          var known = bs.filter(function (b) { return typeof b.t === 'string' && MESH_SIG.indexOf(b.t) >= 0; });
          var all = (R.pre[dev] || []).concat(known);
          if (!all.some(function (b) { return b.t === 'offer'; })) { if (all.length) R.pre[dev] = all.slice(-80); return; }
          delete R.pre[dev];
          var to = linkOf(R, dev);
          if (!to) { R.links[dev] = L; to = L; }
          all.forEach(function (b) { if (live(to)) handle(to, b); });
        });
      });
    }).catch(function (e) { if (e && e.message) HK.toast(e.message); }).then(function () {
      delete R.inc[dev];
      // waehrend des Laufs eingegangen (noch ohne Verbindung): jetzt mit pruefen
      if (took && (R.pend[dev] || []).length && live(R)) incoming(R, dev);
    });
  }
  // Signale nacheinander oeffnen und an die Verbindung geben
  function sigList(L, list) {
    return list.reduce(function (p, d) {
      return p.then(function () { return openSig(L, d).then(function (b) { if (live(L)) handle(L, b); }); });
    }, Promise.resolve());
  }
  // Angebot eines hinzukommenden Geraets beantworten (ohne Klingeln: die Person ist schon im Anruf bzw. tritt bei)
  function acceptOffer(L, b) {
    if (!fpOk(b)) { securityFail(L); return; }
    L.fps = X().sdpFingerprints(b.sdp); L.peerCaps = capsOf(b); L.remoteN = typeof b.n === 'number' ? b.n : 1; peerTracksIn(L, b);
    if (typeof b.pc === 'string' && /^[0-9a-f:]{1,200}$/.test(b.pc)) L.pcFixed = b.pc;
    var pc = L.pc = makePC(L);
    pc.setRemoteDescription({ type: 'offer', sdp: b.sdp }).then(function () { return addLocal(L, pc, true); })
      .then(function () { return pc.createAnswer(); }).then(function (a) { return pc.setLocalDescription(a); }).then(function () {
        if (!live(L)) return;
        return sendSignal(L, sdpBody(L, 'answer', pc.localDescription.sdp, L.remoteN)).then(function () {
          L.established = true; applyRemoteIce(L); flushIce(L); stateOut(L);
          L.connT = setTimeout(function () { if (live(L) && !L.connected) iceFailed(L); }, 30000);
        });
      }).catch(function (e) { if (live(L)) dropLink(L, T('Verbindung nicht aufgebaut: {err}', { err: (e && e.message) || '?' })); });
    drawTiles(roomOf(L));
  }
  // Mit diesem Geraet einem laufenden Anruf beitreten. role: 'member' (Gruppe), 'companion' (Begleitgeraet: ohne Mikrofon
  // und Ton), 'handover' (Hierher uebernehmen; rep = bisheriges eigenes Geraet, sonst das eigene Hauptgeraet laut Liste)
  function join(id, role, video, rep) {
    if (!bridge()) { HK.toast(T('Chats sind auf diesem Gerät noch nicht bereit.')); return; }
    if (C) { if (C.id !== id) HK.toast(T('Du telefonierst gerade schon.')); return; }
    if (!window.RTCPeerConnection) { HK.toast(T('Dieser Browser kann keine Anrufe (WebRTC fehlt).')); return; }
    unring(id); hideRun(id);
    var R = C = newCall({ id: id, role: 'caller' });
    R.companion = role === 'companion';
    if (role !== 'member') { R.mic = false; R.spkOut = false; }   // Begleitgeraet/Uebernahme: erst still (Echo-Schutz)
    audioCtx(); win(R); status(R, T('Verbinde …'));
    var dev = myDev().id;
    config(true).then(function () {
      if (myCaps().indexOf('multi') < 0) throw new Error(T('Dafür braucht dieser Server Saga 2.4.'));
      return api('GET', '/api/calls/' + id + '?device=' + q(dev));
    }).then(function (r) {
      var k = r.call;
      R.call = k; R.chat_id = k.chat_id; R.media = k.media; R.kind = k.kind; R.v2 = k.v === 2; R.peer = k.peer; R.title = titleOf(k.chat_id);
      if (k.dm) { R.dm = true; R.title = (k.peer && k.peer.name) || R.title; }   // 2.5: 1:1 ueber Knoten
      (r.signals || []).forEach(function (s) { R.seen[s.seq] = true; });
      if (k.state === 'ended') throw new Error(T('Der Anruf ist schon beendet.'));
      if (!k.joinable && !(role === 'handover' && k.takeover)) throw new Error(blockText(k.join_block, k.limit, role !== 'member'));   // L4: auch bei vollem Anruf
      R.legs = k.legs || [];
      if (role === 'handover') {
        var mine = R.legs.filter(function (x) { return x.who === meName() && x.device !== dev; });
        var main = mine.filter(function (x) { return x.role !== 'companion'; })[0] || mine[0];
        rep = rep || (main && main.device);
        if (!rep) role = 'member';
        else R.ho = { rep: rep };
      }
      drawPeer(R);
      return R.companion ? new MediaStream() : mediaHint(R, video);
    }).then(function (s) {
      if (!live(R)) { s.getTracks().forEach(function (t) { t.stop(); }); throw null; }
      R.local = s;
      s.getAudioTracks().forEach(function (t) { t.enabled = R.mic; });
      drawMedia(R); sinkPick(R);
      return R.call.topo === 'horn' ? hornJoin(R, role) : offerAll(R, role, rep, false);
    }).catch(function (e) {
      if (!live(R) || e === null) return;
      // Nr. 108/109: auch nach einem Fehler der Beitrittsanfrage selbst (z. B. 5xx) austragen - sonst bleibt ein Bein ohne
      // Person, und die Leiste "Gruppenanruf laeuft · Beitreten" fehlt, weil das Geraet als "dabei" gilt
      if (R.inRoom || R.joinSent) api('POST', '/api/calls/' + id + '/leave', { device: dev }).catch(function () {});
      finish(R, (e && e.message) || T('Beitreten ging nicht.'), 'error');
    });
  }
  // 2785: POST /join mit 429 (Ratenbegrenzung je Konto, CALL_RATE) einmal nach retry_after (Body, sonst 3 s) wiederholen, aber nur bei hoechstens 15 s Wartezeit
  // wiederholen, mit Hinweis im Anruffenster. Legt die Person in der Wartezeit auf (live(R) falsch), gibt es keinen zweiten
  // Versuch; ein zweites 429 geht wie jeder andere Fehler weiter.
  var JOIN_RETRY_MAX_S = 15, JOIN_RETRY_DEF_S = 3;
  function joinPost(R, body) {
    var url = '/api/calls/' + R.id + '/join';
    return api('POST', url, body).catch(function (e) {
      if (!e || e.status !== 429 || !live(R) || R.ending) throw e;
      var ra = e.data && typeof e.data.retry_after === 'number' && e.data.retry_after > 0 ? e.data.retry_after : JOIN_RETRY_DEF_S;
      if (ra > JOIN_RETRY_MAX_S) throw e;                 // Server nennt eine lange Wartezeit: sicher wieder 429, gleich den Fehler zeigen
      status(R, T('Zu viele Beitritte – Beitritt wird gleich wiederholt …'));
      return new Promise(function (ok) { setTimeout(ok, ra * 1000); }).then(function () {
        if (!live(R) || R.ending) throw new Error(T('Beitreten ging nicht.'));       // aufgelegt: kein zweiter Versuch (join() ignoriert es)
        status(R, T('Verbinde …'));
        return api('POST', url, body);
      });
    });
  }
  // 2.5: Beitritt zu einem Anruf ueber einen Knoten - ohne Mesh-Angebote, die Antwort traegt die Kandidaten
  function hornJoin(R, role) {
    if (myCaps().indexOf('horn') < 0) return Promise.reject(new Error(T('Dafür braucht dieses Gerät Saga 2.5.')));
    hornNew(R, null);
    R.joinSent = true;
    var jb = { device: myDev().id, role: role === 'handover' && !R.ho ? 'member' : role, caps: myCaps(), dev_class: mobile ? 'mobile' : 'desktop' };
    if (role === 'handover' && R.ho) jb.replaces = R.ho.rep;
    return joinPost(R, jb).then(function (r) {
      if (!live(R)) { api('POST', '/api/calls/' + R.id + '/leave', { device: myDev().id }).catch(function () {}); return; }
      R.ready = true; R.inRoom = true; R.call = r.call;
      rosterIn(R, r.call.legs, r.call);
      aliveOn(R);
      if (r.call.topo === 'mesh') {                    // 2.5 A3 (S11): Anruf lief nur auf einem Tunnel-Knoten - der Server hat
        hornToMesh(R, r.offer_to || null);             // ihn mit diesem Beitritt auf direkt geschaltet: Angebote nur an groessere IDs
        R.early.splice(0).forEach(function (d) { sigRoute(R, d); });
        return;
      }
      R.early.splice(0).forEach(function (d) { sigRoute(R, d); });
      if (R.ho) {                                      // Uebernahme: warten, bis der Knoten verbunden ist (hoCheck)
        R.hoT = setTimeout(function () { hoFail(R); }, HO_S * 1000);
        R.hoI = setInterval(function () { if (!R.ho || !live(R)) { clearInterval(R.hoI); return; } hoCheck(R); }, 300);
      }
      return hornGo(R, r.call.horn);
    }, function (e) {
      throw new Error(e.data && e.data.join_block ? (e.data.error || blockText(e.data.join_block, e.data.limit)) : e.message);
    });
  }
  // Je anderem Endpunkt eine PeerConnection mit Angebot, alles in einem POST /join. 409 mit neuer Liste: einmal neu.
  function offerAll(R, role, rep, again) {
    var me_ = myDev().id, sig = {};
    Object.keys(R.links).forEach(function (k) { var L = R.links[k]; try { if (L.pc) L.pc.close(); } catch (e) { /* zu */ } L.gone = true; if (L.tile) L.tile.box.remove(); });
    R.links = {};
    var others = (R.legs || []).filter(function (x) { return x.device !== me_; });
    return Promise.all(others.map(function (x) {
      var L = newLink(R, x.device, personOf(x));
      return peerKeys(L).then(function () {
        if (!L.peerDevs[x.device]) throw new Error(T('Unbekanntes Gerät von {name} im Anruf – Beitritt abgebrochen.', { name: x.name || '?' }));
        L.pc = makePC(L); addLocal(L, L.pc, false);
        return L.pc.createOffer().then(function (o) { return L.pc.setLocalDescription(o); }).then(function () {
          L.n = 1;
          sig[x.device] = seal(L, x.device, JSON.stringify(Object.assign(sdpBody(L, 'offer', L.pc.localDescription.sdp, 1), { pc: pair(me_, x.device) })));
        });
      });
    })).then(function () {
      var body = { device: me_, role: role, caps: myCaps(), signals: sig };
      if (rep && role === 'handover') body.replaces = rep;
      R.joinSent = true;
      return joinPost(R, body);
    }).then(function (r) {
      if (!live(R)) { api('POST', '/api/calls/' + R.id + '/leave', { device: me_ }).catch(function () {}); return; }
      R.ready = true; R.inRoom = true; R.call = r.call;
      rosterIn(R, r.call.legs, r.call);
      status(R, links(R).length ? T('Verbinde …') : T('Warte auf die anderen …'));
      aliveOn(R);
      each(R, function (L) { flushIce(L); L.connT = setTimeout(function () { if (live(L) && !L.connected) iceFailed(L); }, 30000); });
      if (R.ho) R.hoT = setTimeout(function () { hoFail(R); }, HO_S * 1000);
      R.early.splice(0).forEach(function (d) { sigRoute(R, d); });
      drawTiles(R); drawCtl(R); drawInfo(R);
    }, function (e) {
      if (e.status === 409 && e.data && Array.isArray(e.data.legs) && !e.data.join_block && !again) { R.legs = e.data.legs; return offerAll(R, role, rep, true); }
      throw new Error(e.data && e.data.join_block ? (e.data.error || blockText(e.data.join_block, e.data.limit)) : e.message);
    });
  }
  // Uebernahme: sobald alle Verbindungen zu anderen Personen stehen, uebernimmt dieses Geraet Ton und Mikrofon und sagt
  // dem bisherigen Geraet Bescheid (state.ready + replaces) - das schaltet im selben Moment ab und verlaesst den Anruf
  function hoCheck(R) {
    R = roomOf(R);
    if (!R.ho || R.ho.done || R.ho.promo || !R.ready || R.done) return;   // promo: Begleitgeraet holt erst Ton-Recht (L3)
    if (R.horn) {
      if (!R.horn.cur) return;                         // 2.5: ueber einen Knoten - verbunden?
    } else {
      var need = links(R).filter(function (L) { return !(L.peer && L.peer.me); });
      if (!need.length || need.some(function (L) { return !L.connected; })) return;
    }
    var rep = R.ho.rep, A = R.horn ? null : linkOf(R, rep);
    R.ho.done = true; clearTimeout(R.hoT); clearInterval(R.hoI);
    R.companion = false; R.took = true;
    setMic(R, true); setSpk(R, true);
    // 2.4 (Web-Runde 2, M1): Kamera wie beim abgebenden Geraet (dessen letzter Zustand ueber die eigene Verbindung);
    // ohne Zustandsmeldung: wie beim Beitreten gewaehlt
    var camWas = A && A.gotState ? !!A.remoteState.cam : null;
    if (camWas === true && !R.cam) toggleCam(R);
    else if (camWas === false && R.cam) toggleCam(R);
    if (R.horn) {
      // ueber einen Knoten keine Direktverbindung zum alten Geraet: Bescheid ueber den Signalweg und zur Sicherheit
      // (aeltere App) dessen Platz kurz danach beim Server abmelden
      // 2.5 (L2): Rueckfall nur fuer genau dieses Bein (gen) und solange dieses Geraet noch dabei ist (by) - ein schneller
      // Rueckwechsel (< 3 s) wirft sonst das zurueckkehrende Geraet hinaus
      var o = {}; o[rep] = JSON.stringify({ t: 'state', ready: true, replaces: rep, mic: micOn(R), cam: !!R.cam, screen: !!R.screen });
      var id0 = R.id, lb = leaveBody(R, rep, 'handover', myDev().id);
      hornSend(R, o).then(function () { setTimeout(function () { api('POST', '/api/calls/' + id0 + '/leave', lb).catch(function () {}); }, 3000); });
    } else if (A && A.established) {
      sendSignal(A, { t: 'state', ready: true, replaces: rep, mic: micOn(R), cam: camWas === null ? !!R.cam : camWas, screen: !!R.screen });
      // L2 (B5): auch im Mesh ein Rueckfall, falls state.ready verloren geht (nach handover_s/2, bedingt wie oben)
      var id1 = R.id, lb1 = leaveBody(R, rep, 'handover', myDev().id);
      setTimeout(function () { api('POST', '/api/calls/' + id1 + '/leave', lb1).catch(function () {}); }, HO_S * 500);
    } else api('POST', '/api/calls/' + R.id + '/leave', leaveBody(R, rep, 'handover', myDev().id)).catch(function () {});   // eigenes Geraet ohne Verbindung
    R.ho = null;
    drawCtl(R); drawInfo(R);
  }
  // Diagnose ho-fail (calldiag): Zustand je Verbindung bzw. des Knotens. why (2.5, Bug 2126) sagt, welcher Weg scheiterte:
  // '' neues Geraet (Frist, hoFail), 'take-to' Begleitgeraet -> Hauptgeraet (Frist), 'take-promo' Befoerderung/Ton-Bein,
  // 'drop' Verbindung waehrend der Uebernahme abgebrochen (L: nur diese)
  function hoDiag(R, why, L) {
    var p = why ? why + ' ' : '';
    if (L) diagEv(R, 'ho-fail', p + linkDiag(L));
    else if (!R.horn) each(R, function (x) { diagEv(R, 'ho-fail', p + linkDiag(x)); });
    else diagEv(R, 'ho-fail', p + 'horn ' + (R.horn.cur ? 'cur' : 'kein Knoten verbunden'));
  }
  function hoFail(R) {
    if (!R.ho || R.ho.done || !live(R)) return;
    // 2.5 (Feldfall 17.11.): woran es hing - Zustand je Verbindung in die Anruf-Diagnose (calldiag), z. B. Antwort da,
    // ICE "checking", Kandidaten je Typ hin/zurueck
    hoDiag(R, '');
    R.ho = null; clearInterval(R.hoI);
    api('POST', '/api/calls/' + R.id + '/leave', leaveBody(R, myDev().id)).catch(function () {});
    R.ending = true;
    finish(R, T('Übernahme hat nicht geklappt – der Anruf läuft auf dem anderen Gerät weiter.'), 'error');
  }
  // Begleitgeraet -> Hauptgeraet ("Hierher übernehmen" im Anruffenster). 2.5 (L3) ueber einen Knoten: erst befoerdern
  // (POST /promote, Token mit Ton-Recht), Ton-Bein mit den neuen Token neu aufbauen (gleiche leg_ref ersetzt das alte am
  // Knoten), dann wie immer state.ready an das alte Geraet. Klappt das nicht: Befoerderung zuruecknehmen.
  function takeOver(R) {
    R = roomOf(R);
    if (!live(R) || R.ho) return;
    var mine = (R.legs || []).filter(function (x) { return x.who === meName() && x.device !== myDev().id; });
    var main = mine.filter(function (x) { return x.role !== 'companion'; })[0] || mine[0];
    if (!main) { R.companion = false; R.took = true; setMic(R, true); setSpk(R, true); drawCtl(R); drawInfo(R); return; }
    var rep = main.device, ho = R.ho = { rep: rep };
    var undo = function () {
      if (ho.promoted) api('POST', '/api/calls/' + R.id + '/promote', { device: rep }).catch(function () {});
      ho.promoted = false;
    };
    if (R.horn && feat('handover2')) {
      ho.promo = true;
      api('POST', '/api/calls/' + R.id + '/promote', { device: myDev().id, dev_class: mobile ? 'mobile' : 'desktop' }).then(function (r) {
        if (!live(R) || R.ho !== ho) return;
        ho.promoted = !r.already;
        if (r.call) rosterIn(R, r.call.legs, r.call);
        return hornReAudio(R, r.horn);
      }).then(function () {
        if (!live(R) || R.ho !== ho) return;
        ho.promo = false; hoCheck(R);
      }).catch(function (e) {
        if (!live(R) || R.ho !== ho) return;
        hoDiag(R, 'take-promo');
        clearTimeout(R.hoT); R.ho = null; undo();
        HK.toast((e && e.message ? e.message + ' – ' : '') + T('Übernahme hat nicht geklappt – der Anruf läuft auf dem anderen Gerät weiter.'));
      });
    } else hoCheck(R);
    if (R.ho) R.hoT = setTimeout(function () {
      if (R.ho === ho && !ho.done) { hoDiag(R, 'take-to'); R.ho = null; undo(); HK.toast(T('Übernahme hat nicht geklappt – der Anruf läuft auf dem anderen Gerät weiter.')); }
    }, HO_S * 1000);
  }
  // Dieses Geraet wurde von einem anderen eigenen Geraet uebernommen: still schalten, Bescheid geben, verlassen
  function handoverOut(R, from) {
    if (!live(R) || R.done) return;
    (R.local ? R.local.getAudioTracks() : []).forEach(function (t) { t.enabled = false; });
    R.spkOut = false; each(R, function (L) { var E = els(L); if (E && E.ra) E.ra.muted = true; });
    // erst "bye" an die anderen (danach nimmt der Server keine Signale dieses Geraets mehr an), dann verlassen
    var byes = [];
    each(R, function (L) { if (L.established && peerCan(L, 'bye') && L.peerDevice !== from) byes.push(sendSignal(L, { t: 'bye', reason: 'handover' })); });
    var x = legOf(R, from), id = R.id, me_ = myDev().id;
    var lb = leaveBody(R, me_, 'handover');           // 2.5 (L5): mit gen - ist dieses Geraet inzwischen wieder beigetreten, gilt es nicht
    Promise.race([Promise.all(byes), new Promise(function (r) { setTimeout(r, 1500); })]).then(function () {
      api('POST', '/api/calls/' + id + '/leave', lb).catch(function () {});
    });
    R.ending = true;
    finish(R, T('Anruf auf {dev} übernommen.', { dev: (x && x.dev_name) || T('anderes Gerät') }), 'info');
  }
  // Gruppenanruf beginnen (Gruppen-, freie und Seiten-Chats): erst allein, alle anderen klingeln (call.invite)
  // dm (2.5): 1:1 im Direkt-Chat ueber einen Knoten - Anzeige wie 1:1 (Name des Gegenuebers), Rueckfall direkt
  function startGroup(chat, video, hinted, dm) {
    if (!window.RTCPeerConnection) { HK.toast(T('Dieser Browser kann keine Anrufe (WebRTC fehlt).')); return; }
    if (!dm && chat.call && chat.call.group === false) { HK.toast(chat.call.group_block || T('Gruppenanrufe gehen in diesem Chat nicht.')); return; }
    // 2.5: ohne bereiten Knoten erst der Hinweis auf die Mesh-Grenze (bekannte Einstellungen: vor dem Anruffenster; "Trotzdem
    // anrufen" ist wieder eine Bedienung, Ton und Kamera lassen sich danach freigeben)
    var big = cfg && cfg.limits && chat.members && chat.members.length > (video ? cfg.limits.endpoints_video : cfg.limits.endpoints_audio);
    if (!hinted && feat('horn') && big) {              // frisch fragen (lokal, wenige ms - die Bedienung gilt noch)
      config(true).then(function () { return hornMeshHint(chat, video); }, function () { return true; })
        .then(function (go) { if (go && !C) startGroup(chat, video, true); });
      return;
    }
    // Rang 4: ohne Gjallarhorn (calls.horn aus, ab Werk) laeuft jeder Gruppenanruf direkt - vorher kam erst beim Beitritt der
    // fuenften Person "voll". Kein Dialog (die Bedienung fuer Kamera/Mikrofon bleibt), nur ein Hinweis
    if (!dm && big && !feat('horn')) HK.toast(T('Direkt zwischen den Geräten sind höchstens {n} Geräte möglich (jedes zählt, auch ein zweites zum Teilen) – dieser Chat hat mehr Mitglieder.', { n: video ? cfg.limits.endpoints_video : cfg.limits.endpoints_audio }), null, null, 8000);
    var R = C = newCall({ chat_id: chat.id, role: 'caller', kind: 'group', media: video ? 'video' : 'audio', v2: (chat.v === 2 || chat.v === 3) });
    R.title = chat.title || chat.name || '';
    if (dm) { R.dm = true; R.peer = chat.peer || {}; R.title = R.peer.name || R.title; }
    audioCtx(); win(R); status(R, T('Kamera und Mikrofon …'));
    config(true).then(function () {
      if (!cfg.enabled) throw new Error(T('Anrufe sind auf diesem Server abgeschaltet.'));
      if (myCaps().indexOf('multi') < 0) throw new Error(T('Gruppenanrufe brauchen Saga 2.4 auf diesem Server.'));
      return hinted ? true : hornMeshHint(chat, video); // 2.5: kein Knoten bereit (frisch abgefragt) -> Hinweis
    }).then(function (go) {
      if (!go) { R.ending = true; finish(R, '', 'info'); closeWin(R); throw null; }
      return mediaHint(R, video);
    }).then(function (s) {
      if (!live(R)) { s.getTracks().forEach(function (t) { t.stop(); }); throw null; }
      R.local = s; R.media = s.getVideoTracks().length ? 'video' : 'audio'; drawMedia(R); sinkPick(R);
      R.id = X().hex(16);
      return api('POST', '/api/calls', Object.assign({ id: R.id, chat_id: R.chat_id, media: R.media, device: myDev().id, caps: myCaps() },
                                                     dm ? { via: 'horn', dev_class: mobile ? 'mobile' : 'desktop' } : {}));
    }).then(function (r) {
      if (!live(R)) { api('POST', '/api/calls/' + r.call.id + '/end', { reason: 'hangup', device: myDev().id }).catch(function () {}); return; }
      if (r.call.topo === 'horn') hornNew(R, r.call.horn);   // 2.5: ueber einen Knoten
      R.ready = true; R.inRoom = true; R.call = r.call; R.v2 = r.call.v === 2;
      rosterIn(R, r.call.legs, r.call);
      R.waiting = !!(dm && r.call.waiting);            // 2.6 (waiting1): 1:1 ueber Knoten - das Gegenueber telefoniert
      status(R, R.waiting ? T('Klopft an …') : T('Klingelt bei den anderen …')); playTone('back'); ringOut(R);
      aliveOn(R);
      R.early.splice(0).forEach(function (d) { sigRoute(R, d); });
      if (R.horn) hornGo(R, r.call.horn);
    }).catch(function (e) {
      if (!live(R) || e === null) return;
      var run = e && e.status === 409 && e.data && e.data.running;
      R.id = null;
      if (dm && e && e.status === 409 && e.data && e.data.fallback === 'direct') {   // 2.5: wie bisher direkt anrufen
        var hb = e.data.horn_block;                     // Horn-Fix: Grund nennen (kein Knoten bzw. alte Gegenstelle)
        // 2.6 (Bugs-DB 2427): busy = Knoten erreichbar, aber ausgelastet (hier nicht "besetzt": fallback geht vor)
        if (hb === 'node') HK.toast(e.data.busy ? T('Anruf-Knoten ausgelastet – direkt verbunden')
          : T('Anruf-Knoten nicht erreichbar – direkt verbunden'), null, null, 8000);
        else if (hb === 'old' || hb === 'peer') HK.toast(T('Gegenstelle veraltet – direkt verbunden'), null, null, 8000);
        R.ending = true; finish(R, '', 'info'); closeWin(R); start(chat, video, true); return;
      }
      if (dm && e && e.status === 409 && e.data && e.data.busy) { finish(R, busyText(e.data, R.peer.name), 'busy'); return; }
      if (run) { finish(R, '', 'error'); closeWin(R); join(run, 'member', video); return; }
      finish(R, (e && e.message) || T('Anruf beendet'), 'error');
    });
  }
  // --- 2.5 Meeting-Ansicht (MEETING-SPEC.md) ---------------------------------------------------------------------------
  // Mesh (Gruppe bzw. 1:1 mit mehr als einer Kachel): eine Person = eine Kachel (alle Geraete mit gleichem `who`), je
  // teilendem Geraet eine Bildschirmkachel (ohne Kamera-Bild-im-Bild), auch fuer ein anderes eigenes Geraet (§4.2, beide
  // Richtungen); eigene Begleitgeraete nie als Personenkachel, der Bildschirm dieses Geraets nie. Layouts Auto,
  // Galerie (Seiten), Sprecher (Hysterese), Praesentation; Buehne + Streifen bzw. Raster. Die Entscheidungen trifft
  // static/meeting.js (window.SagaMeeting, gemeinsame Testvektoren). Jede Verbindung behaelt fuer den Ton einen
  // unsichtbaren Halter (L.tile.holder: nur <audio>); die sichtbaren Kacheln gehoeren zum Raum (R.mt.els).
  var MT = window.SagaMeeting || null;
  function mtPref(k, d) { try { var v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } }
  function mtSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* privat */ } }
  function layoutChoice() { return MT ? MT.layoutPref(mtPref('saga-call-layout', null), mtPref('saga-horn-view', null)) : 'auto'; }
  function reducedMotion() { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); }
  function mtOf(R) {
    R = roomOf(R);
    if (!R.mt) R.mt = { els: {}, pick: MT ? new MT.SpeakerPick() : null, pin: null, page: 0, chipOff: {}, force: '', hidden: {}, zoom: 1, px: 0, py: 0,
                        lay: '', sig: '', view: null, said: 0 };
    return R.mt;
  }
  function layoutName(v) {
    return v === 'gallery' ? T('Galerie') : v === 'speaker' ? T('Sprecher') : v === 'presentation' ? T('Präsentation') : v === 'one' ? T('Einzelansicht') : T('Auto');
  }
  // Teilnehmerliste + Medienzustand je Geraet (Mesh) -> Eingaben fuer SagaMeeting.meetingTiles und die Spuren dazu
  function meetData(R) {
    var here = bridge() ? myDev().id : '', roster = [], media = {}, src = {}, seen = {};
    (R.legs || []).forEach(function (x) {
      if (!x || !x.device || seen[x.device]) return;
      seen[x.device] = true;
      roster.push({ device: x.device, who: x.who || x.device, name: x.name || '', dev_name: x.dev_name || '', role: x.role, me: mineLeg(x) || x.device === here, avatar: x.avatar || null });
    });
    links(R).forEach(function (L) {
      var d = L.peerDevice; if (!d) return;
      var p = L.peer || {};
      if (!seen[d]) { seen[d] = true; roster.push({ device: d, who: p.username || p.handle || d, name: p.name || '', dev_name: '', role: 'member', me: !!p.me, avatar: p.avatar || null }); }
      var rs = L.remoteState || {}, rv = remoteVideo(L), x = legOf(R, d);
      var camT = rs.screen && rs.screenMid == null ? null : rv.camAny;          // Betriebsart A: die eine Spur ist der Bildschirm
      var cam = !!camT && (L.gotState ? !!rs.cam : !camT.muted);
      var scrT = rs.screen && rv.screenAny ? rv.screenAny : null;
      if (scrT && !L.scrAt) L.scrAt = Date.now(); else if (!scrT) L.scrAt = 0;
      media[d] = { mic: L.gotState ? rs.mic !== false : !(x && x.role === 'companion'), cam: cam, screen: !!scrT, level: L.level || 0, screenAt: L.scrAt || 0 };
      src[d] = { cam: cam ? camT : null, scr: scrT, L: L };
    });
    if (here) {
      if (!seen[here]) roster.push({ device: here, who: meName() || here, name: meName(), dev_name: '', role: R.companion ? 'companion' : 'member', me: true });
      var mc = R.cam && R.cam.readyState === 'live' && R.cam.enabled ? R.cam : null;
      media[here] = { mic: micOn(R), cam: !!mc, screen: false, level: 0 };
      src[here] = { cam: mc, scr: null, L: null };
    }
    return { here: here, roster: roster, media: media, src: src };
  }
  function meetCalc(R) {
    var mt = mtOf(R), d = meetData(R), now = Date.now();
    var tiles = MT.meetingTiles(d.roster, d.media, { self: d.here, showNoVideo: mtPref('saga-call-novideo', '1') !== '0', spokeAt: mt.pick.spokeAt(), now: now })
      .filter(function (t) { return !mt.hidden[t.id]; });
    return { d: d, tiles: tiles, lay: MT.pickLayout(tiles, mt.force || layoutChoice(), { reduced: reducedMotion() }), now: now };
  }
  // Meeting-Ansicht an? Gruppe immer; 1:1 erst, wenn es mehr gibt als Gegenueber + eigenes Bild (Teilen, Begleitgeraet mit
  // eigener Kamera, Layout von Hand)
  function meetOn(R) {
    R = roomOf(R);
    if (!R || !MT || R.horn || !R.ui) return false;
    if (R.kind === 'group') return true;
    return meetCalc(R).lay !== 'one';
  }
  function meetSoon(R) {
    R = roomOf(R);
    if (!R || R.mtT || R.horn) return;
    R.mtT = setTimeout(function () { R.mtT = null; if (live(R) && R.ui && !R.done) drawTiles(R); }, 30);
  }
  function meetClear(R) {
    var mt = mtOf(R);
    Object.keys(mt.els).forEach(function (id) { var E = mt.els[id]; E.v.srcObject = null; E.box.remove(); });
    mt.els = {}; mt.view = null;
    if (R.ui) { R.ui.w.classList.remove('meet', 'self-tile'); R.ui.mchip.hidden = true; R.ui.pager.hidden = true; }
  }
  // Ansicht: Mesh-Kacheln (bzw. Einzelansicht im 1:1)
  function drawTiles(R) {
    R = roomOf(R);
    if (!R || !R.ui || R.done) return;
    if (R.horn) { hornDraw(R); return; }
    var mesh = meshView(R), ls = links(R);
    R.ui.w.classList.toggle('mesh', mesh);
    if (!mesh) {
      ls.forEach(function (L) { if (L.tile) { L.tile.box.remove(); L.tile = null; } });
      if (R.meshOn) { R.meshOn = false; meetClear(R); drawCtl(R); }
      var P = primary(R); if (P.pc) { bindRemote(P); drawMedia(P); }
      R.ui.w.classList.remove('tiles');
      return;
    }
    if (!R.meshOn) {                                   // Einzel- -> Meeting-Ansicht: grosse Elemente frei machen
      R.meshOn = true;
      [R.ui.ra, R.ui.rv, R.ui.rv2].forEach(function (m) { m.srcObject = null; });
      R.ui.w.classList.remove('has-video', 'has-small', 'peer-screen', 'peer-muted');
      speakers(R);
      setTimeout(function () { if (live(R)) drawCtl(R); }, 0);
    }
    ls.forEach(function (L) { if (!L.tile) makeTile(R, L); });
    meetDraw(R);
    drawPeer(R);
  }
  // Ton einer Verbindung in der Meeting-Ansicht: nur ein <audio> (Bild zeigen die Kacheln des Raums)
  function makeTile(R, L) {
    var ra = el('audio', 'cl-raudio'); ra.autoplay = true;
    if (R.sinkId && ra.setSinkId) ra.setSinkId(R.sinkId).catch(function () {});
    R.ui.stage.appendChild(ra);
    L.tile = { holder: true, box: ra, ra: ra, rv: el('video'), rv2: el('video'), st: el('div') };
    bindRemote(L);
  }
  function drawTile(L) { if (L.tile) meetSoon(roomOf(L)); }
  // Bughunt D07: unvollstaendige letzte Reihe mittig (Knoten-Raster) - Halbspalten, jede Kachel belegt zwei
  function gridCenter(g, cols) {
    var kids = [].slice.call(g.children), n = kids.length, r = cols > 1 ? n % cols : 0;
    kids.forEach(function (k) { k.style.gridColumn = ''; });
    if (!r) { delete g.dataset.center; return; }
    g.dataset.center = '1';
    g.style.setProperty('--cols2', String(cols * 2));
    kids[n - r].style.gridColumn = (cols - r + 1) + ' / span 2';
  }
  function meetLabel(t) {
    if (t.kind === 'screen') return t.devName ? T('Bildschirm von {name} ({dev})', { name: t.name || '?', dev: t.devName }) : T('Bildschirm von {name}', { name: t.name || '?' });
    if (t.me) return T('Du');
    return t.kind === 'cam' && t.devName ? (t.name || '?') + ' (' + t.devName + ')' : (t.name || '?');
  }
  function meetEl(R, t) {
    var mt = mtOf(R), E = mt.els[t.id];
    if (E) return E;
    var box = el('div', 'cl-tile cl-mtile'); box.setAttribute('role', 'listitem'); box.tabIndex = -1; box.dataset.id = t.id;
    var v = el('video', 'cl-tv'); v.autoplay = true; v.muted = true; v.playsInline = true; v.setAttribute('playsinline', '');
    var av = HK.avatarImg(el('span', 'cl-av', (t.name || '?').charAt(0).toUpperCase()), t.avatar || null, 56); av.setAttribute('aria-hidden', 'true');
    var lab = el('div', 'cl-tl'), tm = el('span', 'cl-tm'), tsp = el('span', 'cl-tspk'), tp = el('span', 'cl-tpin'), ts = el('span', 'cl-tscr');
    tm.appendChild(icon('micOff')); tsp.appendChild(icon('spk')); tp.appendChild(icon('pin')); ts.appendChild(icon('screen'));
    var nm = el('b'), dv = el('span', 'cl-td');
    [ts, tm, tsp, tp, nm, dv].forEach(function (x) { lab.appendChild(x); });
    var st = el('div', 'cl-tst'); st.hidden = true;
    var mb = btn(icon('more'), 'cl-mini cl-tmb', function (e) { e.stopPropagation(); meetMenu(R, t.id, mb); }, T('Kachelmenü'));
    mb.tabIndex = -1;
    [v, av, lab, st, mb].forEach(function (x) { box.appendChild(x); });
    box.addEventListener('click', function () {      // Streifen: Antippen holt die Kachel auf die Buehne (= anheften)
      if (box.parentNode === R.ui.mstrip && mt.pin !== t.id) { mt.pinAt = Date.now(); meetPin(R, t.id, true); }
    });
    box.addEventListener('dblclick', function (e) {
      e.preventDefault();
      if (Date.now() - (mt.pinAt || 0) < 500) return;
      var cur = mt.els[t.id] && mt.els[t.id].t;
      if (cur && cur.kind === 'screen' && box.parentNode === R.ui.mbig) meetFull(R, true); else meetPin(R, t.id);
    });
    box.addEventListener('contextmenu', function (e) { e.preventDefault(); meetMenu(R, t.id, box); });
    box.addEventListener('keydown', function (e) {
      if (e.target !== box) return;
      if (e.key === 'Enter') { e.preventDefault(); meetPin(R, t.id); }
      else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); meetMenu(R, t.id, mb); }
    });
    v.addEventListener('loadeddata', function () { meetSoon(R); });
    E = mt.els[t.id] = { box: box, v: v, av: av, nm: nm, dv: dv, st: st, mb: mb, track: null, t: t };
    return E;
  }
  // Kachel fuellen: Spur (nur mit Videoplatz), Name, Zustand, Vorlesetext
  function meetSet(R, E, t, vidOn, src) {
    var mt = mtOf(R), s = src[t.dev] || {};
    E.t = t;
    var tr = !vidOn ? null : t.kind === 'screen' ? s.scr : t.video ? s.cam : null;
    if (tr && tr.readyState !== 'live') tr = null;
    if (tr !== E.track) { E.track = tr; E.v.srcObject = tr ? new MediaStream([tr]) : null; if (tr) E.v.play().catch(function () {}); }
    var frames = !!tr && E.v.readyState >= 2 && E.v.videoWidth > 0;
    var b = E.box, spk = tileSpeaking(R, mt, t);
    b.classList.toggle('has-video', frames);
    b.classList.toggle('peer-screen', t.kind === 'screen');
    b.classList.toggle('cl-me', !!t.me);
    b.classList.toggle('muted', t.kind !== 'screen' && !t.mic);
    b.classList.toggle('pinned', mt.pin === t.id);
    b.classList.toggle('speaking', spk);
    b.classList.toggle('wait', !!s.L && !s.L.connected);
    b.dataset.dev = t.dev;
    var name = meetLabel(t);
    if (E.nm.textContent !== name) E.nm.textContent = name;
    E.nm.title = name;
    E.dv.textContent = '';
    var stt = s.L && s.L.tile && s.L.tile.st ? s.L.tile.st.textContent : '';
    E.st.textContent = stt; E.st.hidden = !stt;
    var lab = [name];
    if (t.kind !== 'screen') {
      if (spk) lab.push(T('spricht'));
      if (!t.mic) lab.push(T('stumm'));
      lab.push(t.video ? T('Kamera an') : T('keine Kamera'));
    }
    if (mt.pin === t.id) lab.push(T('angeheftet'));
    b.setAttribute('aria-label', lab.join(', '));
    if (frames && E.v.paused) E.v.play().catch(function () {});
  }
  function meetPlace(par, kids) {
    kids.forEach(function (k, i) { if (par.children[i] !== k) par.insertBefore(k, par.children[i] || null); });
    // Roving-Tabindex: eine Kachel je Liste ist per Tab erreichbar, Pfeile wandern (§10)
    var act = kids.filter(function (k) { return k.tabIndex === 0; })[0] || kids[0];
    kids.forEach(function (k) { k.tabIndex = k === act ? 0 : -1; });
  }
  function meetDraw(R) {
    var ui = R.ui, mt = mtOf(R), c = meetCalc(R), tiles = c.tiles, byId = {};
    ringSet(R);                                        // 2125: Sprechring nur ab 3 Personen
    tiles.forEach(function (t) { byId[t.id] = t; });
    if (mt.pin && !byId[mt.pin]) { mt.pin = null; HK.toast(T('Angeheftete Ansicht beendet'), null, null, 3000); }
    // Teilen beginnt: Ansage; in der Galerie einmalig der Hinweis "… teilt den Bildschirm – Anzeigen" (§2.5)
    var scrs = tiles.filter(function (t) { return t.kind === 'screen'; }), old = mt.sig || '';
    var sig = scrs.map(function (t) { return t.id + '@' + t.screenAt; }).join(',');
    if (sig !== old) {
      var fresh = scrs.filter(function (t) { return old.indexOf(t.id + '@' + t.screenAt) < 0; });
      mt.sig = sig;
      if (fresh.length) {
        var f = fresh[fresh.length - 1];
        meetSay(R, T('{name} teilt den Bildschirm', { name: f.name || '?' }));
        if (c.lay === 'gallery' && !mt.force) meetShareHint(R, f);
        mt.zoom = 1; mt.px = mt.py = 0;
      }
      if (!scrs.length && ui.mhint) { ui.mhint.remove(); ui.mhint = null; }
    }
    if (c.lay !== mt.lay) { if (mt.lay) meetSay(R, T('Layout: {name}', { name: layoutName(c.lay) })); mt.lay = c.lay; mt.page = 0; }
    var A = MT.arrange(tiles, c.lay, { pin: mt.pin, speaker: mt.pick.cur, spokeAt: mt.pick.spokeAt(), now: c.now });
    var W = ui.meet.clientWidth || ui.stage.clientWidth || window.innerWidth, H = ui.meet.clientHeight || ui.stage.clientHeight || window.innerHeight;
    var side = MT.stripSide(W, H, c.lay), stripOff = c.lay === 'presentation' && mtPref('saga-call-strip', '0') === '1';
    var box = ui.meet;
    box.className = 'cl-meet lay-' + c.lay + ' strip-' + side.side + (stripOff ? ' strip-off' : '') + (A.strip.length ? ' has-strip' : '');
    box.style.setProperty('--strip', side.size + 'px');
    ui.w.classList.add('meet');
    ui.w.classList.toggle('self-tile', !A.float);
    // Galerie: Seiten (Pfeile, Punkte), Spalten je Fensterklasse
    var gridIds = A.grid, pg = null, gg = null;
    if (c.lay === 'gallery') {
      var per = MT.galleryGrid(gridIds.length, W, H).perPage;
      pg = MT.pageOf(gridIds, mt.page, per); mt.page = pg.page; gridIds = pg.items;
      gg = MT.galleryGrid(gridIds.length, W, H);
    }
    var order = [].concat(A.stage ? [A.stage] : [], A.strip, gridIds).map(function (id) { return byId[id]; }).filter(Boolean);
    var budget = gg ? gg.video : MT.videoBudget(W, H);
    if (c.lay !== 'gallery') budget = Math.min(budget, (MT.windowClass(W, H) === 'phone' ? 3 : 6) + (A.stage ? 1 : 0));   // Streifen: hoechstens 6 Videos (Handy 3)
    var vids = MT.videoFor(order, budget, { pin: mt.pin, speaker: mt.pick.cur, spokeAt: mt.pick.spokeAt() });
    var want = {};
    var put = function (id) { var t = byId[id]; if (!t) return null; var E = meetEl(R, t); want[id] = true; meetSet(R, E, t, !!vids[id], c.d.src); return E.box; };
    var st = A.stage ? put(A.stage) : null;
    meetPlace(ui.mbig, st ? [st] : []);
    meetPlace(ui.mstrip, A.strip.map(put).filter(Boolean));
    meetPlace(ui.mgrid, gridIds.map(put).filter(Boolean));
    Object.keys(mt.els).forEach(function (id) { if (!want[id]) { mt.els[id].v.srcObject = null; mt.els[id].box.remove(); delete mt.els[id]; } });
    // Galerie: gleich grosse 16:9-Kacheln, so gross wie moeglich, letzte Reihe mittig (flex)
    if (gg) {
      var gw = ui.mgrid.clientWidth || W, gh = ui.mgrid.clientHeight || H, cols = gg.cols, rows = Math.max(1, Math.ceil(gridIds.length / cols)), gap = 8;
      var tw = Math.min((gw - gap * (cols - 1)) / cols, ((gh - gap * (rows - 1)) / rows) * 16 / 9);
      ui.mgrid.style.setProperty('--tw', Math.max(MT.K.MIN_TILE_W, Math.floor(tw)) + 'px');
      ui.mgrid.dataset.cols = String(cols);
    }
    var pages = pg ? pg.pages : 1;
    ui.pager.hidden = pages <= 1;
    if (pages > 1) {
      ui.pgT.textContent = T('Seite {n} von {m}', { n: pg.page + 1, m: pages });
      ui.pgPrev.disabled = pg.page <= 0; ui.pgNext.disabled = pg.page >= pages - 1;
    }
    var stT = A.stage ? byId[A.stage] : null;
    ui.mbig.setAttribute('aria-label', stT ? T('Bühne: {name}', { name: meetLabel(stT) }) : T('Bühne'));
    ui.mstrip.setAttribute('aria-label', T('Teilnehmende, {n}', { n: A.strip.length }));
    ui.mgrid.setAttribute('aria-label', T('Teilnehmende, {n}', { n: gridIds.length }));
    // Hinweis-Chip "… teilt den Bildschirm" unten links in der Buehne (statt Banner oben), x blendet ihn fuer diese Freigabe aus
    var chipKey = stT && stT.kind === 'screen' ? stT.id + '@' + stT.screenAt : '';
    ui.mchip.hidden = !chipKey || !!mt.chipOff[chipKey];
    if (!ui.mchip.hidden) {
      var ct = T('{name} teilt den Bildschirm', { name: stT.name || '?' }) + (stT.devName ? ' (' + stT.devName + ')' : '');
      ui.mchipT.textContent = ct; ui.mchipT.title = ct; ui.mchip.dataset.key = chipKey;
    }
    meetZoomApply(R);
    var hid = mtPref('saga-call-novideo', '1') === '0' ? MT.hiddenNoVideo(c.d.roster, c.d.media, { self: c.d.here, showNoVideo: false, spokeAt: mt.pick.spokeAt(), now: c.now }) : [];
    ui.mnov.hidden = !hid.length;
    if (hid.length) ui.mnov.textContent = T('+ {n} ohne Video', { n: hid.length });
    ui.w.classList.toggle('tiles', tiles.length > 0);
    mt.view = { layout: c.lay, choice: mt.force || layoutChoice(), stage: A.stage, strip: A.strip, grid: gridIds, page: pg ? pg.page : 0, pages: pages, float: A.float,
                video: Object.keys(vids).length, hidden: hid.length, stripSide: side.side, stripSize: side.size };
    drawShare(R);
    selfFit(R);
    if (R.plist) meetList(R);
    idleCheck(R);
  }
  // Ansage fuer Screenreader (polite, hoechstens eine je 10 s, keine bei Sprecherwechsel)
  function meetSay(R, s) {
    var mt = mtOf(R), now = Date.now();
    if (!R.ui || !R.ui.say || now - mt.said < 10000) return;
    mt.said = now; R.ui.say.textContent = s;
  }
  function meetShareHint(R, t) {
    var ui = R.ui; if (!ui) return;
    if (ui.mhint) ui.mhint.remove();
    var h = ui.mhint = el('div', 'cl-mhint'); h.setAttribute('role', 'status');
    h.appendChild(el('span', null, T('{name} teilt den Bildschirm', { name: t.name || '?' })));
    h.appendChild(btn(T('Anzeigen'), 'cl-pill cl-mhint-go', function () { var mt = mtOf(R); mt.force = 'presentation'; h.remove(); ui.mhint = null; drawTiles(R); drawCtl(R); }));
    h.appendChild(btn(icon('x'), 'cl-mini cl-mhint-x', function () { h.remove(); ui.mhint = null; }, T('Schließen')));
    ui.w.appendChild(h);
    setTimeout(function () { if (ui.mhint === h) { h.remove(); ui.mhint = null; } }, 12000);
  }
  function meetPin(R, id, quiet) {
    var mt = mtOf(R);
    mt.pin = mt.pin === id ? null : id;
    mt.zoom = 1; mt.px = mt.py = 0;
    if (!quiet) meetSay(R, mt.pin ? T('angeheftet') : T('Lösen'));
    if (R.horn) { var H = R.horn; H.pin = mt.pin; if (mt.pin) hornSetView(R, 'speaker'); else hornDraw(R); return; }
    drawTiles(R);
  }
  // Kachelmenue: Fuer mich anheften / Loesen, Vollbild (Bildschirm), Ausblenden (ohne Video, Galerie)
  function meetMenuClose(R) { var m = R.ui && R.ui.w.querySelector('.cl-tmenu'); if (m) { m.remove(); idlePoke(R); } }
  function meetMenu(R, id, anchor) {
    var mt = mtOf(R), E = mt.els[id]; if (!E || !R.ui) return;
    meetMenuClose(R); layoutMenu(R, false);
    var t = E.t, m = el('div', 'cl-tmenu'); m.setAttribute('role', 'menu'); m.setAttribute('aria-label', meetLabel(t));
    var item = function (txt, fn) { var b = btn(txt, 'cl-tmenu-i', function () { meetMenuClose(R); fn(); }); b.setAttribute('role', 'menuitem'); m.appendChild(b); return b; };
    item(mt.pin === id ? T('Lösen') : T('Für mich anheften'), function () { meetPin(R, id); });
    if (t.kind === 'screen') item(T('Vollbild'), function () { if (mt.pin !== id && mtOf(R).view && mtOf(R).view.stage !== id) meetPin(R, id, true); meetFull(R, true); });
    if (!t.video && !t.me && mt.lay === 'gallery') item(T('Ausblenden'), function () { mt.hidden[id] = true; drawTiles(R); });
    m.addEventListener('keydown', function (e) {
      var its = [].slice.call(m.querySelectorAll('.cl-tmenu-i')), i = its.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); meetMenuClose(R); E.box.focus(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); its[(i + (e.key === 'ArrowDown' ? 1 : its.length - 1)) % its.length].focus(); }
    });
    R.ui.w.appendChild(m);
    var r = (anchor || E.box).getBoundingClientRect(), wr = R.ui.w.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(wr.width - m.offsetWidth - 8, r.left - wr.left)) + 'px';
    m.style.top = Math.max(8, Math.min(wr.height - m.offsetHeight - 8, r.top - wr.top + 36)) + 'px';
    var f = m.querySelector('.cl-tmenu-i'); if (f) f.focus({ preventScroll: true });
    setTimeout(function () {
      var off = function (e) { if (!m.parentNode) { document.removeEventListener('pointerdown', off, true); return; } if (!m.contains(e.target)) { meetMenuClose(R); document.removeEventListener('pointerdown', off, true); } };
      document.addEventListener('pointerdown', off, true);
    }, 0);
    idleCheck(R);
  }
  // Vollbild: Anruffenster (Knopf, F) bzw. Buehne (Doppelklick auf den geteilten Bildschirm); ohne API: Leisten aus
  function fsEl() { return document.fullscreenElement || document.webkitFullscreenElement || null; }
  function meetFull(R, stage) {
    if (!R.ui) return;
    if (fsEl()) { (document.exitFullscreen || document.webkitExitFullscreen).call(document); return; }
    var t = stage ? R.ui.mbig : R.ui.w, rq = t.requestFullscreen || t.webkitRequestFullscreen;
    var fb = function () { R.ui.w.classList.toggle('pseudo-full'); if (R.ui.w.classList.contains('pseudo-full')) { R.ui.idle = true; idleCheck(R); } };
    if (!rq) { fb(); return; }
    try { var p = rq.call(t); if (p && p.catch) p.catch(fb); } catch (e) { fb(); }
  }
  // Zoom fuer Betrachtende (geteilter Bildschirm auf der Buehne): 1x-4x, verschieben per Ziehen, Chip "200 %" 2 s
  function meetStageVid(R) {
    var mt = mtOf(R), id = mt.view && mt.view.stage, E = id && mt.els[id];
    return E && E.t.kind === 'screen' ? E : null;
  }
  function meetZoom(R, z, keep) {
    var mt = mtOf(R), E = meetStageVid(R); if (!E) return false;
    mt.zoom = Math.max(1, Math.min(4, Math.round(z * 100) / 100));
    if (mt.zoom === 1 || !keep) { mt.px = mt.py = 0; }
    meetZoomApply(R);
    var ui = R.ui;
    ui.zchipT.textContent = Math.round(mt.zoom * 100) + ' %';
    clearTimeout(ui.zchipTm);
    ui.zchip.hidden = mt.zoom === 1;                  // zurueckgesetzt: Chip sofort weg, sonst 2 s sichtbar
    if (!ui.zchip.hidden) ui.zchipTm = setTimeout(function () { ui.zchip.hidden = true; }, 2000);
    return true;
  }
  function meetZoomApply(R) {
    var mt = mtOf(R), ui = R.ui; if (!ui) return;
    var E = meetStageVid(R);
    Object.keys(mt.els).forEach(function (id) { var x = mt.els[id]; if (x !== E) x.v.style.transform = ''; });
    if (!E) { mt.zoom = 1; mt.px = mt.py = 0; return; }
    var W = ui.mbig.clientWidth, H = ui.mbig.clientHeight, mx = (mt.zoom - 1) * W / 2, my = (mt.zoom - 1) * H / 2;
    mt.px = Math.max(-mx, Math.min(mx, mt.px)); mt.py = Math.max(-my, Math.min(my, mt.py));
    E.v.style.transform = mt.zoom > 1 ? 'translate(' + mt.px + 'px,' + mt.py + 'px) scale(' + mt.zoom + ')' : '';
    ui.mbig.classList.toggle('zoomed', mt.zoom > 1);
  }
  function meetZoomInit(R) {
    var ui = R.ui, big = ui.mbig, drag = null;
    big.addEventListener('wheel', function (e) {          // Trackpad-Pinch kommt als Strg+Rad
      if (!e.ctrlKey || !meetStageVid(R)) return;
      e.preventDefault(); meetZoom(R, mtOf(R).zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1), true);
    }, { passive: false });
    big.addEventListener('pointerdown', function (e) {
      var mt = mtOf(R); if (mt.zoom <= 1 || e.button !== 0) return;
      drag = { x: e.clientX, y: e.clientY, px: mt.px, py: mt.py };
      try { big.setPointerCapture(e.pointerId); } catch (x) { /* egal */ }
    });
    big.addEventListener('pointermove', function (e) {
      if (!drag) return; var mt = mtOf(R);
      mt.px = drag.px + e.clientX - drag.x; mt.py = drag.py + e.clientY - drag.y; meetZoomApply(R);
    });
    var up = function () { drag = null; };
    big.addEventListener('pointerup', up); big.addEventListener('pointercancel', up);
  }
  // Layout-Menue (Knopf in der Bedienleiste, L): Auto / Galerie / Sprecher / Praesentation, Kacheln ohne Video, eigenes Bild
  function layoutSet(R, v) {
    var mt = mtOf(R);
    mtSet('saga-call-layout', v); mt.force = ''; mt.page = 0;
    if (R.horn) hornLayout(R); else drawTiles(R);
    drawCtl(R); meetSay(R, T('Layout: {name}', { name: layoutName(v) }));
  }
  function layoutMenu(R, open) {
    var ui = R.ui; if (!ui) return;
    var m = ui.w.querySelector('.cl-lmenu');
    if (open === undefined) open = !m;
    if (!open) { if (m) { m.remove(); var b = ui.ctl.querySelector('.cl-layout'); if (b) b.setAttribute('aria-expanded', 'false'); idlePoke(R); } return; }
    meetMenuClose(R);
    if (m) m.remove();
    m = el('div', 'cl-lmenu'); m.setAttribute('role', 'menu'); m.setAttribute('aria-label', T('Layout'));
    var cur = mtOf(R).force || layoutChoice(), anyScr = R.horn ? !!hornSources(R).scr : !!(mtOf(R).sig);
    [['auto', 'A'], ['gallery', 'G'], ['speaker', 'P'], ['presentation', '']].forEach(function (x) {
      var b = btn(layoutName(x[0]), 'cl-lmenu-i cl-lmenu-r' + (cur === x[0] ? ' on' : ''), function () { layoutMenu(R, false); layoutSet(R, x[0]); });
      b.setAttribute('role', 'menuitemradio'); b.setAttribute('aria-checked', String(cur === x[0]));
      if (x[1]) { b.title = layoutName(x[0]) + ' (' + x[1] + ')'; }
      if (x[0] === 'presentation' && !anyScr) { b.disabled = true; b.title = T('Nur aktiv, wenn jemand teilt'); }
      m.appendChild(b);
    });
    m.appendChild(el('hr'));
    var chk = function (txt, key, def, fn) {
      var on = mtPref(key, def) !== '0', b = btn(txt, 'cl-lmenu-i cl-lmenu-c' + (on ? ' on' : ''), function () { mtSet(key, on ? '0' : '1'); layoutMenu(R, false); fn(); });
      b.setAttribute('role', 'menuitemcheckbox'); b.setAttribute('aria-checked', String(on)); m.appendChild(b);
    };
    if (!R.horn) chk(T('Kacheln ohne Video zeigen'), 'saga-call-novideo', '1', function () { drawTiles(R); });
    chk(T('Eigenes Bild zeigen'), 'saga-call-selfshow', '1', function () { drawMedia(R); });
    m.addEventListener('keydown', function (e) {
      var its = [].slice.call(m.querySelectorAll('.cl-lmenu-i:not([disabled])')), i = its.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); layoutMenu(R, false); var lb = ui.ctl.querySelector('.cl-layout'); if (lb) lb.focus(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); its[(i + (e.key === 'ArrowDown' ? 1 : its.length - 1)) % its.length].focus(); }
    });
    ui.w.appendChild(m);
    var lb = ui.ctl.querySelector('.cl-layout');
    if (!lb || !lb.offsetParent) lb = ui.ctl.querySelector('.cl-more') || lb;   // schmal: ueber dem Knopf "Mehr"
    if (lb) {
      lb.setAttribute('aria-expanded', 'true');
      var r = lb.getBoundingClientRect(), wr = ui.w.getBoundingClientRect();
      m.style.left = Math.max(8, Math.min(wr.width - m.offsetWidth - 8, r.left - wr.left + r.width / 2 - m.offsetWidth / 2)) + 'px';
      m.style.bottom = Math.max(8, wr.bottom - r.top + 8) + 'px';
    }
    var f = m.querySelector('.cl-lmenu-i.on') || m.querySelector('.cl-lmenu-i'); if (f) f.focus({ preventScroll: true });
    setTimeout(function () {
      var off = function (e) { if (!m.parentNode) { document.removeEventListener('pointerdown', off, true); return; } if (!m.contains(e.target) && !(lb && lb.contains(e.target))) { layoutMenu(R, false); document.removeEventListener('pointerdown', off, true); } };
      document.addEventListener('pointerdown', off, true);
    }, 0);
    idleCheck(R);
  }
  // Layout-Knopf zeigen? Nicht im 1:1 ohne Teilen und ohne zusaetzliche Kachel (§2)
  function layoutBtnOn(R) {
    if (!MT || !R.ui) return false;
    if (R.horn) return !!R.horn.L && ((R.legs || []).length >= 3 || !!hornSources(R).scr);
    if (!meshView(R)) return false;
    var c = meetCalc(R);
    return c.tiles.length > 2 || c.tiles.some(function (t) { return t.kind === 'screen'; }) || (mtOf(R).force || layoutChoice()) !== 'auto';
  }
  // Knoten: Layout-Wahl auf die Knoten-Ansicht abbilden (Galerie = Kacheln, Sprecher/Praesentation = Sprecheransicht;
  // Auto: Sprecheransicht ab fuenf Kacheln, den Bildschirm zeigt die Knoten-Ansicht ohnehin gross)
  function hornLayout(R) {
    var H = R.horn; if (!H) return;
    var v = mtOf(R).force || layoutChoice(), n = hornPersons(R).length;
    H.view = v === 'gallery' ? 'grid' : v === 'speaker' || v === 'presentation' ? 'speaker' : (R.dm || n >= 5 ? 'speaker' : 'grid');
    if (H.view === 'grid') H.pin = null;
    hornDraw(R);
  }

  // Teilnehmerliste im Mesh (§9): je Person eine Zeile (Avatar, Name, Geraete grau, Mikro/Kamera/Bildschirm), Anheften;
  // ab 900 px Fensterbreite Seitenleiste rechts (schiebt die Buehne zusammen), darunter ueberlagernd
  function meetList(R) {
    R = roomOf(R); var ui = R.ui; if (!ui) return;
    var p = ui.w.querySelector('.cl-plist.cl-mlist');
    if (!R.plist || R.horn) { if (p) p.remove(); if (!R.horn) addClose(R); ui.w.classList.remove('plist-side'); if (R.meshOn) meetSoon(R); return; }
    if (!p) { p = el('div', 'cl-plist cl-mlist'); p.setAttribute('role', 'complementary'); p.setAttribute('aria-label', T('Teilnehmende')); ui.w.appendChild(p); }
    var c = meetCalc(R), ppl = MT.people(c.d.roster, c.d.media), mt = mtOf(R), fk = focusKey(p);
    p.textContent = '';
    var hd = el('div', 'cl-plist-h'); hd.appendChild(el('b', null, T('Teilnehmende ({n})', { n: ppl.length })));
    addHead(R, hd);
    hd.appendChild(btn(icon('x'), 'cl-mini', function () { R.plist = false; addClose(R); meetList(R); drawCtl(R); }, T('Schließen')));
    p.appendChild(hd);
    var ul = el('ul', 'cl-plist-l');
    ppl.forEach(function (P) {
      var li = el('li', 'cl-pl' + (mt.pick && mt.pick.speaking[P.who] ? ' speaking' : ''));
      var av = HK.avatarImg(el('span', 'cl-av cl-av-s', (P.name || '?').charAt(0).toUpperCase()), P.avatar || null, 32); av.setAttribute('aria-hidden', 'true');
      var t = el('div', 'cl-pl-t');
      t.appendChild(el('b', null, shortName(P.name || '?', 18) + (P.me ? ' (' + T('du') + ')' : '')));
      t.appendChild(el('span', 'cl-td', P.devices.map(function (d) { return (d.dev_name || T('Gerät')) + (d.role === 'companion' ? ' (' + T('Begleitgerät') + ')' : ''); }).join(' · ')));
      li.appendChild(av); li.appendChild(t);
      var ic = el('span', 'cl-pl-m');
      if (!P.mic) { ic.appendChild(icon('micOff')); ic.title = T('stumm'); }
      if (P.devices.some(function (d) { return d.screen; })) ic.appendChild(icon('screen'));
      li.appendChild(ic);
      if (!P.me) {
        var tid = P.who, on = mt.pin === tid;
        li.appendChild(btn(on ? T('Lösen') : T('Für mich anheften'), 'cl-pill cl-pl-pin', function () { meetPin(R, tid); meetList(R); }));
      }
      ul.appendChild(li);
    });
    p.appendChild(ul);
    awayList(R, p); focusBack(p, fk);
    var side = plistSide(ui.w);
    if (ui.w.classList.contains('plist-side') !== side) { ui.w.classList.toggle('plist-side', side); if (R.meshOn) meetSoon(R); }
  }

  // --- Leisten ausblenden (§6.1): nach 4 s ohne Bedienung, nie bei Ton ohne Bild, offenem Menue, wichtiger Meldung,
  // Maus/Fokus auf Kopf oder Leiste, ohne Verbindung. Ausgeblendet bleibt sichtbar: Sprechring, eigene Teilen-Leiste.
  function idleInit(c) {
    var ui = c.ui, w = ui.w;
    var poke = function () { idlePoke(c); };
    ['pointermove', 'keydown', 'wheel'].forEach(function (k) { w.addEventListener(k, poke, { passive: true }); });
    w.addEventListener('focusin', poke);
    // Touch: das erste Tippen auf die Buehne bei ausgeblendeten Leisten zeigt sie nur und loest nichts aus
    w.addEventListener('pointerdown', function (e) {
      var R = roomOf(c);
      if (R.ui && R.ui.w.classList.contains('idle') && e.pointerType !== 'mouse') { R.ui.swallow = Date.now(); }
      poke();
    }, true);
    w.addEventListener('click', function (e) {
      var R = roomOf(c);
      if (R.ui && R.ui.swallow && Date.now() - R.ui.swallow < 800) { R.ui.swallow = 0; e.stopPropagation(); e.preventDefault(); }
    }, true);
    [ui.top, ui.ctl].forEach(function (b) {
      b.addEventListener('pointerenter', function (e) { if (e.pointerType === 'mouse') { roomOf(c).ui.over = true; idleCheck(roomOf(c)); } });
      b.addEventListener('pointerleave', function () { var R = roomOf(c); if (R.ui) { R.ui.over = false; idlePoke(R); } });
    });
    idlePoke(c);
  }
  function idlePoke(c) {
    var R = roomOf(c); if (!R || !R.ui) return;
    var ui = R.ui;
    if (ui.idle) { ui.idle = false; idleCheck(R); }
    clearTimeout(ui.idleT);
    ui.idleT = setTimeout(function () { if (R.ui === ui) { ui.idle = true; idleCheck(R); } }, MT ? MT.K.IDLE_MS : 4000);
  }
  function idleCheck(R) {
    R = roomOf(R); if (!R || !R.ui || !MT) return;
    var ui = R.ui, w = ui.w, ae = document.activeElement;
    var phase = R.done ? 'ended' : R.horn ? (R.horn.cur ? 'connected' : 'connecting') : links(R).some(function (L) { return L.connected; }) ? 'connected' : 'connecting';
    var video = w.classList.contains('has-video') || w.classList.contains('horn-scr') || !!w.querySelector('.cl-meet .cl-tile.has-video, .cl-grid .cl-tile.has-video');
    var menu = !!(ui.hint || w.querySelector('.cl-plist, .cl-rpop, .cl-tmenu, .cl-lmenu, .cl-keys, .cl-mhint, .cl-hint'));
    var notice = (!ui.st.hidden && ui.st.classList.contains('err')) || (ui.un && !ui.un.hidden) || (ui.mf && !ui.mf.hidden)
      || !!w.querySelector('.cl-wait, .cl-quiet');      // 2.6: Anklopf-/stille Leiste - Bedienung bleibt sichtbar (Zeiger)
    var over = !!ui.over || !!(ae && ae !== document.body && (ui.top.contains(ae) || ui.ctl.contains(ae)));
    var hide = MT.hideControls(ui.idle, phase, video, false, menu, notice, over) && !w.classList.contains('small');
    if (w.classList.contains('idle') !== hide) w.classList.toggle('idle', hide);
  }

  // --- Eigenes Bild (§7): Seitenverhaeltnis der Kamera, Groesse S/M/L, Ecken, Minimieren -----------------------------------
  function selfFit(R) {
    R = roomOf(R); if (!R || !R.ui || !MT) return;
    var lv = R.ui.lv, sv = R.ui.sv, st = R.ui.stage, p = selfPrefs();
    if (p.hidden) { sv.style.width = ''; sv.style.height = ''; return; }   // Blase (44 px) aus dem CSS
    // Bugs-DB 2161: Seitenverhaeltnis des eigenen Video-Tracks (nach Drehung) bestimmt Rahmen UND Breitenregel; ohne
    // bekanntes Verhaeltnis (0) entscheidet die Lage der Buehne mit 9:16 (Handy) bzw. 16:9 - wie bisher
    var ar = lv.videoWidth && lv.videoHeight ? lv.videoWidth / lv.videoHeight : 0;
    var s = MT.selfPipSize(st.clientWidth || window.innerWidth, st.clientHeight || window.innerHeight, ar, p.size || 'M', mobile ? 9 / 16 : 16 / 9);
    if (R.ui.w.classList.contains('small')) { sv.style.width = ''; sv.style.height = ''; return; }
    sv.style.width = s.w + 'px'; sv.style.height = s.h + 'px';
  }

  // Bugs-DB 2125: Sprechring nur in Gruppen - Ring nur, wenn im Anruf mindestens 3 verschiedene Personen sind (eigene
  // Begleitgeraete, role companion, zaehlen nicht als weitere Person; Regel in SagaMeeting.speakRingOn, gemeinsame Vektoren
  // "speakRing" mit iOS/Android). Gilt gleich fuer Mesh, 1:1 ueber den Knoten (topo horn, kind group mit dm) und Gruppen.
  // Die Fensterklasse cl-spkring schaltet nur den Ring (calls.css); die Klasse speaking (Lautsprechersymbol, Vorlesetext,
  // Markierung in der Liste, Buehne) bleibt wie bisher. Beide Pegel-Schleifen (speakers, hornSpeakers) rufen das 3x je
  // Sekunde: kommt eine dritte Person dazu bzw. geht sie, folgt der Ring nach hoechstens 330 ms.
  function ringPeople(R) {
    var ros = (R.legs || []).map(function (x) { return { device: x.device, who: x.who || '', role: x.role, me: mineLeg(x) }; });
    links(R).forEach(function (L) {          // Mesh ohne Liste (aeltere 1:1): Gegenueber aus den Verbindungen
      if (!L.peerDevice || legOf(R, L.peerDevice)) return;
      var p = L.peer || {};
      ros.push({ device: L.peerDevice, who: p.username || p.handle || '', role: 'member', me: !!p.me });
    });
    return ros;
  }
  function ringSet(R) {
    if (!R || !R.ui || !R.ui.w) return false;
    var on = MT && MT.speakRingOn ? MT.speakRingOn(ringPeople(R), meName() || '\u0000') : personCount(R) >= 3;
    if (R.ui.w.classList.contains('cl-spkring') !== on) R.ui.w.classList.toggle('cl-spkring', on);
    return on;
  }

  // Bugs-DB 2472 (ueberall gleich): eigener Sprechring auch im Mesh - bisher nur ueber den Knoten (2458). Eigene Kachel =
  // Meeting-Ansicht mit dem eigenen Bild als Kachel (nicht schwebend, Klasse self-tile); nur dann wird der eigene Pegel
  // gemessen (getStats am Ton-Sender, media-source wie hornSelfLevel - wie 2459 im Knoten). Regel SagaMeeting.SelfRing:
  // > 0,03, 600 ms Nachlauf, stumm sofort aus; zu sehen ist der Ring wie bei allen Kacheln nur ab 3 Personen (2125).
  // Die eigene Stimme geht NICHT in die Sprecher-Hysterese (Buehne) - Ring und Buehne bleiben getrennt.
  function meshSelfTile(R) {
    var mt = R && R.mt;
    if (!R || !R.meshOn || R.horn || !mt || !R.ui || !R.ui.w.classList.contains('self-tile')) return false;
    return Object.keys(mt.els).some(function (k) { return !!mt.els[k].t.me; });
  }
  function meshSelfLevel(R) {
    var S = mtOf(R).self || (mtOf(R).self = {});
    if (S.busy) return;
    var L = links(R).filter(function (x) { return x.pc && x.connected && audioSender(x); })[0], snd = L && audioSender(L);
    if (!snd || !snd.getStats) return;
    S.busy = true;
    snd.getStats().then(function (st) {
      var lv = 0; st.forEach(function (x) { if (x.type === 'media-source' && x.kind === 'audio' && typeof x.audioLevel === 'number') lv = x.audioLevel; });
      S.selfLevel = micOn(R) ? lv : 0; S.selfAt = Date.now(); S.n = (S.n || 0) + 1;
    }).catch(function () {}).then(function () { S.busy = false; });
  }
  // Kachel "spricht" (Klasse speaking: Ring ab 3 Personen, Lautsprechersymbol, Vorlesetext); eigene Kachel per SelfRing
  function tileSpeaking(R, mt, t) {
    if (t.kind === 'screen') return false;
    if (t.me) return meshSelfTile(R) && selfRingOn(R, mt.self || (mt.self = {}));
    return !!(mt.pick && mt.pick.speaking[t.who]) && t.mic;
  }

  // Sprecher: Pegel der empfangenen Tonspur (RTP-Quelle, ohne getStats) - 3x je Sekunde; Personen-Pegel = Maximum ueber
  // ihre Geraete, Sprechring und Buehne mit Hysterese (SagaMeeting.SpeakerPick)
  function speakers(R) {
    clearInterval(R.spkT);
    R.spkT = setInterval(function () {
      if (!live(R)) { clearInterval(R.spkT); return; }
      ringSet(R);                                      // 2125: Ring nur ab 3 Personen
      if (!meshView(R)) return;
      if (meshSelfTile(R)) meshSelfLevel(R);           // 2472: eigener Pegel nur mit eigener Kachel (wie ueber den Knoten)
      var best = null, top = 0.03, now = Date.now(), lv = {};
      links(R).forEach(function (L) {
        var rc = L.pc && L.pc.getReceivers ? L.pc.getReceivers().filter(function (r) { return r.track && r.track.kind === 'audio'; })[0] : null;
        var src = rc && rc.getSynchronizationSources ? rc.getSynchronizationSources()[0] : null;
        L.level = src && typeof src.audioLevel === 'number' && L.remoteState.mic !== false ? src.audioLevel : 0;
        if (L.level > top) { top = L.level; best = L; }
        var x = legOf(R, L.peerDevice), who = (x && x.who) || (L.peer && L.peer.username) || L.peerDevice;
        if (!(L.peer && L.peer.me)) lv[who] = Math.max(lv[who] || 0, L.level);
      });
      if (best) { R.spk = best.peerDevice; R.spkAt = now; } else if (now - (R.spkAt || 0) > 1500) R.spk = null;
      if (!MT) return;
      var mt = mtOf(R), was = mt.pick.cur;
      mt.pick.update(now, lv, meName());
      Object.keys(mt.els).forEach(function (id) {
        var E = mt.els[id], t = E.t;
        E.box.classList.toggle('speaking', tileSpeaking(R, mt, t));
      });
      if (mt.pick.cur !== was && mt.lay === 'speaker' && !mt.pin) meetSoon(R);
    }, 330);
  }

  // --- 2.4: Leiste "Anruf laeuft" (anderes eigenes Geraet im Anruf, Gruppenanruf im Chat) ---------------------------------
  var RUN = {}, runT = null;
  function runCheck() { clearTimeout(runT); runT = setTimeout(pending, 400); }
  function hideRun(id) { var b = RUN[id]; if (b) { b.remove(); delete RUN[id]; } }
  function joinHere(id, role, video) {
    if (CHATS && bridge()) { join(id, role, video); return; }
    if (CHATS) { HK.toast(T('Zum Annehmen erst Chats auf diesem Gerät einrichten bzw. entsperren.')); return; }
    var h = '/chats#join-' + id + '-' + role + (video ? '-video' : '');
    var w = window.open(h, 'hk-chats'); if (w) w.focus(); else location.href = h;
  }
  function runBar(x) {
    var here = bridge() ? myDev().id : null, mine = x.mine || [];
    var group = x.kind === 'group' && !x.dm;               // 2.5: 1:1 ueber Knoten wie 1:1
    var show = !(C && C.id === x.id) && x.state !== 'ended' && !RINGS[x.id] && (here === null || mine.indexOf(here) < 0)
      && (group ? true : x.state === 'active' && mine.length > 0);
    if (!show) { hideRun(x.id); return; }
    var b = RUN[x.id];
    if (!b) { b = RUN[x.id] = el('div', 'cl-run'); b.setAttribute('role', 'status'); document.body.appendChild(b); }
    b.textContent = '';
    var other = (x.legs || []).filter(function (l) { return mine.indexOf(l.device) >= 0; });
    var main = other.filter(function (l) { return l.role !== 'companion'; })[0] || other[0];
    var video = x.media === 'video';
    b.appendChild(el('span', 'cl-run-ic', video ? '🎥' : '📞'));
    var txt = el('span', 'cl-run-t');
    if (mine.length) txt.textContent = T('Anruf läuft auf {dev}', { dev: (main && main.dev_name) || T('anderem Gerät') }) + (group ? '' : ' · ' + ((x.peer && x.peer.name) || ''));
    else txt.textContent = T('Gruppenanruf läuft') + ' · ' + T('{n} Geräte', { n: (x.legs || []).length });
    b.appendChild(txt);
    if (!x.joinable) {
      b.appendChild(el('span', 'cl-run-s', blockText(x.join_block, x.limit, mine.length > 0)));
      // 2.5 (L4/E6): voller Anruf - Hinzufuegen nicht, Hierher uebernehmen schon (das ersetzte Geraet zaehlt nicht)
      if (x.takeover && mine.length) b.appendChild(btn(T('Hierher übernehmen'), 'cl-pill cl-run-go', function () { joinHere(x.id, 'handover', video); }, T('Anruf ohne Unterbrechung auf dieses Gerät holen')));
      return;
    }
    if (mine.length) {
      b.appendChild(btn(T('Hinzufügen'), 'cl-pill', function () { joinHere(x.id, 'companion', false); }, T('Dieses Gerät als Begleitgerät hinzufügen (ohne Mikrofon und Ton)')));
      b.appendChild(btn(T('Hierher übernehmen'), 'cl-pill cl-run-go', function () { joinHere(x.id, 'handover', video); }, T('Anruf ohne Unterbrechung auf dieses Gerät holen')));
    } else {
      if (video) b.appendChild(btn(T('Nur mit Ton'), 'cl-pill', function () { joinHere(x.id, 'member', false); }));
      b.appendChild(btn(T('Beitreten'), 'cl-pill cl-run-go', function () { joinHere(x.id, 'member', video); }, T('Dem Gruppenanruf beitreten')));
    }
  }

  // --- Verbindung, Pruefung, Qualitaet ---------------------------------------------------------------------------------
  function onConn(c) {
    if (!live(c) || !c.pc) return;
    var st = c.pc.connectionState || c.pc.iceConnectionState, ice = c.pc.iceConnectionState;
    if ((st === 'connected' || st === 'completed') && ice !== 'failed' && ice !== 'disconnected') {
      clearTimeout(c.failT); clearTimeout(c.discT); c.discT = null; c.failT = null; c.tries = 0;
      if (c.restarting) { c.restarting = false; c.path = ''; c.net = ''; }
      if (!c.connected) {
        c.connected = true; c.t0 = Date.now(); stopTone(); clearTimeout(c.connT); stateOut(c);
        var R = roomOf(c);
        if (!R.since) R.since = c.t0;
        screenOn(c);                                   // 2.4: teile ich schon, bekommt eine neue Verbindung den Bildschirm
        hoCheck(R); drawInfo(R);
      }
      status(c, ''); roomSettled(c); tick(c); poll(c);
    } else if (st === 'disconnected' || ice === 'disconnected') {
      status(c, T('Verbindung unterbrochen – versuche es weiter …'));
      // 2.4: kommt die Verbindung nicht von selbst wieder (Netzwechsel), ICE neu aushandeln
      if (!c.discT) c.discT = setTimeout(function () { c.discT = null; var x = c.pc && c.pc.iceConnectionState; if (live(c) && (x === 'disconnected' || x === 'failed')) restartIce(c); }, DISC_S * 1000);
    } else if (st === 'failed' || ice === 'failed') {
      if (!restartIce(c) && !c.failT) iceFailed(c);     // laufende Frist (failT) abwarten, sonst wie bisher beenden
    }
  }
  function iceFailed(c) {
    fail(c, cfg && cfg.turn ? T('Keine Verbindung möglich – auch nicht über den TURN-Server. Bitte später erneut versuchen.')
      : T('Direktverbindung nicht möglich (z. B. strenge Firewall oder Mobilfunknetz). Der Admin kann einen TURN-Server eintragen.'), 'failed');
  }
  // Nach dem Verbinden: DTLS-Fingerabdruck des Gegenuebers (getStats) muss zur SIGNIERTEN SDP passen; Weg (direkt/Relais)
  // Alle 2 s ein getStats: Fingerabdruck pruefen, Weg erkennen, Qualitaet, Bitrate-Regeln anwenden
  function poll(c) {
    if (!c.pc) return;
    c.pc.getStats().then(function (rep) {
      if (!live(c)) return;
      checkPath(c, rep); quality(c, rep); applyRates(c);
      var R = roomOf(c);
      if (!R.horn) {
        var pn = pathOf(c);
        diagMeta(R, 'p2p', pn === 'relay-tcp' ? 'tcp' : c.net ? 'udp' : '?', '');
        diagRep(R, rep, 'p' + String(c.peerDevice || '').slice(0, 6) + ':');
      }
    }).catch(function () {});
  }
  function checkPath(c, rep) {
    (function () {
      var tr = null, pair = null, certFp = null, byId = {};
      rep.forEach(function (s) { byId[s.id] = s; if (s.type === 'transport' && !tr) tr = s; });
      if (tr && tr.remoteCertificateId && byId[tr.remoteCertificateId]) {
        var cert = byId[tr.remoteCertificateId];
        certFp = (cert.fingerprintAlgorithm || '').toLowerCase() + ' ' + String(cert.fingerprint || '').toUpperCase();
      }
      if (certFp && c.fps.length && c.fps.indexOf(certFp) < 0) { securityFail(c); return; }
      c.verified = !!certFp || c.fps.length > 0;
      if (tr && tr.selectedCandidatePairId) pair = byId[tr.selectedCandidatePairId];
      if (!pair) rep.forEach(function (s) { if (s.type === 'candidate-pair' && (s.selected || s.nominated) && s.state === 'succeeded' && !pair) pair = s; });
      if (pair) {
        var l = byId[pair.localCandidateId], r = byId[pair.remoteCandidateId];
        c.path = (l && l.candidateType === 'relay') || (r && r.candidateType === 'relay') ? 'relay' : 'direct';
        // 2.4: genauer Weg fuer die Bitrate-Regeln. Ob das GEGENUEBER ueber TCP relayt, sieht man hier nicht - das meldet
        // es selbst in state.path
        // ICE-TCP ohne Relais hat dieselben Nachteile (Head-of-Line-Blocking) -> Grenzen von "Relais TCP"
        var net = l && l.candidateType === 'relay' ? (/^(tcp|tls)$/.test(String(l.relayProtocol || l.protocol || '').toLowerCase()) ? 'relay-tcp' : 'relay-udp')
          : l && String(l.protocol || '').toLowerCase() === 'tcp' ? 'relay-tcp' : c.path === 'relay' ? 'relay-udp' : 'direct';
        if (net !== c.net) { if (c.net) diagEv(c, 'path', c.net + '>' + net); c.net = net; if (c.connected) stateOut(c); }
      }
      drawInfo(c);
    })();
  }
  // Schlechterer Weg von beiden Seiten
  function pathOf(c) {
    var a = PATHS.indexOf(c.net), b = PATHS.indexOf(c.remoteState.path);
    return PATHS[Math.max(a, b, 0)];
  }
  // Sende-Parameter nach §1.3 setzen (nur bei Aenderung; setParameters ist billig, aber nicht kostenlos)
  function applyRates(c) {
    if (!c.pc || !c.pc.getSenders || !live(c)) return;
    var path = pathOf(c), want = c.remoteState.want || 'large', share = !!(c.screen && c.scrMode === 'track');
    c.pc.getSenders().forEach(function (snd) {
      var tr = snd.track; if (!tr || !snd.getParameters || !snd.setParameters) return;
      var kind = tr.kind === 'audio' ? 'audio' : tr === c.screen ? 'screen' : 'cam';
      // Platz je Sender: audio, video (Kamera-m-Zeile, in Betriebsart A auch der Bildschirm), screen (eigene m-Zeile, E3)
      var slot = tr.kind === 'audio' ? 'audio' : c.scrTr && snd === c.scrTr.sender ? 'screen' : 'video';
      var h = 0; try { h = (tr.getSettings && tr.getSettings().height) || 0; } catch (e) { h = 0; }
      var want_ = rules(kind, path, want, endpoints(c), h, share), key = kind + ':' + JSON.stringify(want_);    // 2.4: ab 3 Endpunkten Mesh-Werte
      if (c.rates[slot] === key) return;
      var p = snd.getParameters();
      if (!p.encodings || !p.encodings.length) return;                 // noch nicht ausgehandelt
      var e = p.encodings[0];
      ['maxBitrate', 'maxFramerate', 'scaleResolutionDownBy', 'active'].forEach(function (k) { if (want_[k] !== undefined) e[k] = want_[k]; });
      if (kind !== 'screen' && e.maxFramerate && want_.maxFramerate === undefined) delete e.maxFramerate;
      if (tr.kind === 'video') p.degradationPreference = want_.degradationPreference || 'balanced';
      c.rates[slot] = key;
      var done = function () { c.applied = c.applied || {}; c.applied[slot] = Object.assign({ kind: kind, path: path, want: want }, want_); };
      snd.setParameters(p).then(done, function () {
        // aeltere Browser kennen degradationPreference nicht: ohne nochmal (frische Parameter, neue Transaktion)
        var q = snd.getParameters(); if (!q.encodings || !q.encodings.length) throw new Error('-');
        ['maxBitrate', 'maxFramerate', 'scaleResolutionDownBy', 'active'].forEach(function (k) { if (want_[k] !== undefined) q.encodings[0][k] = want_[k]; });
        return snd.setParameters(q).then(done);
      }).catch(function () { if (c.rates[slot] === key) delete c.rates[slot]; });
    });
    // Relais TCP: Kamera waehrend des Teilens aus (Hinweis beim Teilenden)
    var off = share && path === 'relay-tcp' && !!c.cam;
    if (off !== !!c.camPaused) { c.camPaused = off; drawShare(c); }
  }
  function quality(c, rep) {
    (function () {
      var lost = 0, recv = 0, rtt = null, bytes = 0, ai = null, ao = null;
      rep.forEach(function (s) {
        if (s.type === 'inbound-rtp') { lost += s.packetsLost || 0; recv += s.packetsReceived || 0; bytes += s.bytesReceived || 0; }
        if (s.type === 'inbound-rtp' && (s.kind || s.mediaType) === 'audio') ai = s;
        if (s.type === 'outbound-rtp' && (s.kind || s.mediaType) === 'audio') ao = s;
        if (s.type === 'candidate-pair' && (s.nominated || s.selected) && s.currentRoundTripTime != null) rtt = s.currentRoundTripTime;
      });
      soundStats(c, ai, ao);
      var d = (c._q || { lost: 0, recv: 0 }), dl = lost - d.lost, dr = recv - d.recv;
      c._q = { lost: lost, recv: recv };
      var loss = dr + dl > 0 ? dl / (dr + dl) : 0;
      c.q = rtt == null && !dr ? '' : (loss > 0.08 || rtt > 0.6) ? 'bad' : (loss > 0.02 || rtt > 0.3) ? 'mid' : 'good';
      c.bytesIn = bytes;
      drawInfo(c);
    })();
  }
  // Ton-Diagnose aus getStats: kommen Audio-Pakete an, spielt das <audio>-Element sie ab, geht eigener Ton raus?
  function soundStats(c, ai, ao) {
    var pk = ai ? ai.packetsReceived || 0 : 0, prev = c._snd || { pk: 0, idle: 0 }, fresh = pk > prev.pk;
    c._snd = { pk: pk, idle: fresh ? 0 : prev.idle + 1 };
    var ra = c.ui && c.ui.ra;
    c.audio = { packetsIn: pk, bytesIn: ai ? ai.bytesReceived || 0 : 0, samplesIn: ai ? ai.totalSamplesReceived || 0 : 0,
                levelIn: ai && ai.audioLevel != null ? ai.audioLevel : null, bytesOut: ao ? ao.bytesSent || 0 : 0,
                playing: !!(ra && ra.srcObject && !ra.paused) };
    if (fresh && ra && ra.paused && !c.audioBlocked) { bindRemote(c); playAudio(c); }
    c.snd = !c.connected ? '' : c.audioBlocked ? 'blocked' : fresh && c.audio.playing ? 'ok' : c._snd.idle >= 2 || (fresh && !ra) ? 'none' : c.snd || '';
  }
  // Wiedergabe: Ton ueber das eigene <audio> (nur Audiospuren), Bild stumm im <video> (nur Videospuren). Bei jeder
  // Aenderung der Spuren ein frischer MediaStream - einem schon gesetzten Stream spaeter hinzugefuegte Spuren spielt
  // Safari nicht zuverlaessig ab (Ton kommt oft nach dem Bild an).
  // E3: zwei Videospuren (Kamera und Bildschirm) - gross der Bildschirm, klein die Kamera; c.swap tauscht
  // Wiedergabe-Elemente einer Verbindung: eigene Kachel (Kachelansicht) bzw. die grossen Elemente des Anruffensters
  function els(c) {
    if (c.tile) return c.tile;
    var R = roomOf(c);
    return R.ui && !meshView(R) && primary(R) === c ? R.ui : null;     // Einzelansicht: nur die Hauptverbindung
  }
  function bindRemote(c) {
    var E = els(c);
    if (!E) return;
    var live = function (t) { return t.readyState === 'live'; };
    if (E.holder) {                                    // 2.5 Meeting-Ansicht: nur Ton, das Bild zeigen die Kacheln des Raums
      var at = c.remote.getAudioTracks().filter(live), hv = E.ra.srcObject ? E.ra.srcObject.getTracks() : [];
      if (!(at.length === hv.length && at.every(function (t) { return hv.indexOf(t) >= 0; }))) E.ra.srcObject = at.length ? new MediaStream(at) : null;
      playAudio(c); meetSoon(roomOf(c));
      return;
    }
    var rvt = remoteVideo(c), big = [], small = [];
    if (rvt.screen) {
      var sc = rvt.screen, cm = rvt.camAny && c.remoteState.cam ? rvt.camAny : null;
      if (c.swap && cm) { big = [cm]; small = [sc]; } else { big = [sc]; small = cm ? [cm] : []; }
    } else if (rvt.camAny) big = [rvt.camAny];
    else big = c.remote.getVideoTracks().filter(live).slice(0, 1);
    [[E.ra, c.remote.getAudioTracks().filter(live)], [E.rv, big.filter(live)], [E.rv2, small.filter(live)]].forEach(function (x) {
      var m = x[0], want = x[1], have = m.srcObject ? m.srcObject.getTracks() : [];
      if (want.length === have.length && want.every(function (t) { return have.indexOf(t) >= 0; })) return;
      m.srcObject = want.length ? new MediaStream(want) : null;
    });
    playAudio(c);
  }
  // play() kann an der Autoplay-Regel scheitern (Anruf im neu geoeffneten Tab, Safari ohne Bedienung): dann Knopf
  // "Ton einschalten" - jede Bedienung im Fenster versucht es erneut
  function playAudio(c) {
    var E = els(c), ra = E && E.ra;
    // Begleitgeraet: Wiedergabe stumm (Echo-Schutz); Ton eigener Geraete nie abspielen
    if (ra) ra.muted = !roomOf(c).spkOut || !!(c.peer && c.peer.me);
    if (ra && !ra.paused && c.audioBlocked) { c.audioBlocked = false; c.snd = ''; drawInfo(c); }
    if (!ra || !ra.srcObject || !ra.paused || c.done) return;
    var p; try { p = ra.play(); } catch (e) { p = null; }
    if (p && p.then) p.then(function () {
      if (c.audioBlocked) { c.audioBlocked = false; c.snd = ''; drawInfo(c); }
    }, function (e) {
      diagPlay(roomOf(c), 'direkt', e);
      if (e && e.name === 'NotAllowedError' && !c.done && ra.paused) { c.audioBlocked = true; c.snd = 'blocked'; drawInfo(c); }
    });
  }
  // Im Klick "Anrufen"/"Annehmen" (Nutzer-Geste) das <audio> einmal starten - Safari (iOS/macOS) erlaubt das spaetere
  // play() nach den asynchronen Schritten (Schluessel, getUserMedia, SDP) sonst nicht
  function unlockAudio(c) {
    var ra = c.ui && c.ui.ra; if (!ra) return;
    try { var p = ra.play(); if (p && p.catch) p.catch(function () {}); } catch (e) { /* egal */ }
  }
  document.addEventListener('pointerdown', function () { if (C) each(C, function (L) { if (L.audioBlocked) playAudio(L); }); }, true);
  document.addEventListener('keydown', function () { if (C) each(C, function (L) { if (L.audioBlocked) playAudio(L); }); }, true);
  // Esc schliesst Runensiegel bzw. Teilnehmerliste im Anruf (Nr. 071)
  document.addEventListener('keydown', function (e) {
    var H = C && C.horn; if (e.key !== 'Escape' || !H || !(H.rpop || H.plist)) return;
    e.preventDefault(); e.stopPropagation();
    if (H.rpop) { H.rpop = false; hornRunePop(C); drawInfo(C); } else { H.plist = false; hornList(C); drawCtl(C); }
  });
  // Ausgabegeraet (nur wo der Browser es kann und es mehrere gibt): Auswahl merken
  function sinkPick(c) {
    var ra = c.ui && c.ui.ra;
    if (!ra || typeof ra.setSinkId !== 'function' || !navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    navigator.mediaDevices.enumerateDevices().then(function (list) {
      var outs = list.filter(function (d) { return d.kind === 'audiooutput' && d.deviceId && d.deviceId !== 'communications'; });
      if (!c.ui || outs.length < 2 || c.ui.sink) return;
      var want = ''; try { want = localStorage.getItem('saga-call-sink') || ''; } catch (e) { /* privat */ }
      // Bughunt D14: runder Knopf (Lautsprecher) mit Menue statt nativem Auswahlfeld - passt zu den anderen Knoepfen und
      // schneidet keine Geraetenamen ab
      var cur = outs.some(function (d) { return d.deviceId === want; }) ? want : outs[0].deviceId;
      var nameOf = function (id) { var i = 0, n = ''; outs.forEach(function (d, j) { if (d.deviceId === id) { i = j; n = d.label; } }); return n || T('Ausgabe {n}', { n: i + 1 }); };
      var apply = function () {
        c.sinkId = cur === 'default' ? '' : cur;                      // auch fuer die Kacheln (Kachelansicht)
        ra.setSinkId(c.sinkId).catch(function (e) { HK.toast(T('Tonausgabe nicht umschaltbar: {err}', { err: e.message })); });
        each(c, function (L) { if (L.tile && L.tile.ra.setSinkId) L.tile.ra.setSinkId(c.sinkId).catch(function () {}); });
      };
      var sb = btn(icon('spk'), 'cl-mini cl-sink', function () {
        HK.openMenu(sb, function (m) {
          m.textContent = ''; m.appendChild(HK.menuLabel(T('Tonausgabe')));
          outs.forEach(function (d) {
            var it = HK.menuItem(nameOf(d.deviceId), function () {
              cur = d.deviceId; sb.title = T('Tonausgabe') + ': ' + nameOf(cur);
              try { localStorage.setItem('saga-call-sink', cur); } catch (e) { /* privat */ }
              apply(); sb.focus();
            }, { on: d.deviceId === cur });
            it.setAttribute('role', 'menuitemradio'); it.setAttribute('aria-checked', String(d.deviceId === cur));
            m.appendChild(it);
          });
        });
      }, T('Tonausgabe'));
      sb.title = T('Tonausgabe') + ': ' + nameOf(cur); sb.setAttribute('aria-haspopup', 'menu'); sb.setAttribute('aria-expanded', 'false');
      if (want && cur === want && want !== 'default') apply();
      c.ui.sink = sb; c.ui.tb.insertBefore(sb, c.ui.tb.firstChild);
    }).catch(function () {});
  }
  function tick(c) {
    var R = roomOf(c);
    clearInterval(R.statsT);
    R.statsT = setInterval(function () { if (!live(R)) return clearInterval(R.statsT); each(R, poll); }, 2000);
  }
  // 2.4: Lebenszeichen mit dem eigenen Geraet - "left": dieses Geraet ist nicht mehr im Anruf (z. B. uebernommen)
  function aliveOn(c) {
    c = roomOf(c);
    clearInterval(c.alive);
    c.alive = setInterval(function () {
      if (!live(c) || !c.id) return clearInterval(c.alive);
      api('POST', '/api/calls/' + c.id + '/alive', { device: myDev().id }).then(function (r) {
        if (r.state === 'ended') remoteEnded(c, { reason: r.reason });
        else if (r.leg === 'left' && !c.done) finish(c, T('Dieses Gerät ist nicht mehr im Anruf.'), 'info');
      }).catch(function (e) { if (HK.mfaBlocked || (e && e.status === 403 && e.data && e.data.code === 'mfa_setup_required')) clearInterval(c.alive); });   // 2777
    }, ((cfg && cfg.alive_s) || 15) * 1000);
  }

  // --- Bedienung -------------------------------------------------------------------------------------------------
  // Zustand ans Gegenueber. 2.4: dazu pip, want (wie gross es uns zeigen soll) und path - immer, auch ohne reneg
  // (aeltere Gegenstellen ignorieren die Felder)
  function wantNow(c) { return c.pip || document.visibilityState === 'hidden' ? 'small' : 'large'; }
  function stateAll(c) { var R = roomOf(c); if (R && R.horn) { hornStateOut(R); hornList(R); return; } each(c, stateOut); }
  function stateOut(c) {
    if (!c.ready || !c.pc && !c.peerDevice) return;
    c.wantSent = wantNow(c);
    var o = { t: 'state', mic: micOn(c), cam: !!(c.cam && c.cam.readyState === 'live' && c.cam.enabled), screen: !!c.screen,
              pip: !!c.pip, want: { video: c.wantSent }, path: c.net || undefined };
    // 2.5 (§4.3): Ton an/aus fuer den Echo-Schutz der eigenen Geraete; ask_mute nur an ein eigenes Geraet und nur einmal
    if (c.peer && c.peer.me) { o.spk = !!roomOf(c).spkOut; if (c.askMute) { o.ask_mute = true; c.askMute = false; } }
    // E3: welche m-Zeile was traegt (nur fuer 2.4-Gegenstellen mit screen2; aeltere ignorieren unbekannte Felder ohnehin)
    if (myCaps().indexOf('screen2') >= 0) {
      var m = myTracks(c), sm = myScreenMid(c);
      o.tracks = m.tracks; o.msid = m.msid;
      if (sm != null) o.screen_mid = sm;
      if (c.screen) o.screen_audio = !!c.mix;
    }
    sendSignal(c, o);
  }
  var visT = null;
  document.addEventListener('visibilitychange', function () {
    clearTimeout(visT);
    visT = setTimeout(function () { var c = C; if (c && !c.done && links(c).some(function (L) { return L.connected; }) && wantNow(c) !== c.wantSent) stateAll(c); }, 600);
  });
  // 2.5 (Bugs-DB 2198): Aufnahme haengt stumm (Spur muted, z. B. WebKit nach setMicrophoneActive(false)) -> der Klick gibt sie
  // frei statt stummzuschalten
  function toggleMic(c) { var R = roomOf(c); if (micHint(R)) micFree(R); else if (R.mic) setMic(R, false); else echoGuard(R, function () { setMic(R, true); }); }
  // 2.5 Echo-Schutz (MEETING-SPEC §4.3): schaltet man auf einem Begleitgeraet Mikrofon oder Ton ein, waehrend ein anderes
  // eigenes Geraet im Anruf Mikrofon oder Ton an hat -> Blatt "Ist das MacBook im selben Raum?". "Hier einschalten, … stumm"
  // schickt dem anderen Geraet state.ask_mute (nur zwischen eigenen Geraeten, Ende-zu-Ende versiegelt wie jedes Signal).
  function echoGuard(R, go) {
    R = roomOf(R);
    if (!R.companion || !R.ui) { go(); return; }
    var other = null, L0 = null;
    if (R.horn) {
      (R.legs || []).forEach(function (x) { var st_ = R.horn.st[x.device] || {}; if (!other && mineLeg(x) && x.device !== myDev().id && st_.mic !== false) other = x; });
    } else {
      links(R).forEach(function (L) {
        var rs = L.remoteState || {};
        if (!L0 && L.peer && L.peer.me && L.connected && (rs.mic !== false || rs.spk === true)) { L0 = L; other = legOf(R, L.peerDevice) || { dev_name: '' }; }
      });
    }
    if (!other) { go(); return; }
    var dv = other.dev_name || T('anderes Gerät'), can = !!L0 && peerCan(L0, 'askmute');
    if (R.ui.echo) R.ui.echo.remove();
    var box = R.ui.echo = el('div', 'cl-hint cl-echo'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', T('Echo vermeiden'));
    box.appendChild(el('b', null, T('Ist {dev} im selben Raum? Dann gibt es Echo.', { dev: dv })));
    if (!can) box.appendChild(el('p', 'cl-hint-s', T('Bitte am Gerät {dev} stummschalten.', { dev: dv })));
    var row = el('div', 'cl-hint-b'), close = function () { box.remove(); if (R.ui) R.ui.echo = null; idlePoke(R); };
    row.appendChild(btn(T('Abbrechen'), 'cl-pill cl-echo-no', close));
    row.appendChild(btn(T('Trotzdem einschalten'), 'cl-pill cl-echo-any', function () { close(); go(); }));
    if (can) row.appendChild(btn(T('Hier einschalten, {dev} stumm', { dev: dv }), 'cl-pill cl-hint-go cl-echo-go', function () {
      close(); L0.askMute = true; stateOut(L0); go();
    }));
    box.appendChild(row);
    R.ui.w.appendChild(box);
    var f = box.querySelector('.cl-echo-go') || box.querySelector('.cl-echo-any'); if (f) f.focus({ preventScroll: true });
    box.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } });
    idleCheck(R);
  }
  // Mikrofon an/aus fuer alle Verbindungen. Begleitgeraet ohne Mikrofon-Spur: erst jetzt freigeben und einsetzen
  function setMic(c, on) {
    c = roomOf(c);
    var a = c.local ? c.local.getAudioTracks()[0] : null;
    if (on && !a && c.local && navigator.mediaDevices) {
      navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).then(function (s) {
        if (!live(c)) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
        var t = s.getAudioTracks()[0]; c.local.addTrack(t);
        each(c, function (L) { var snd = L.pc && audioSender(L); if (snd && !c.mix) snd.replaceTrack(t).then(function () { delete L.rates.audio; applyRates(L); }); });
        if (c.horn) hornMic(c);                       // 2.5 (L3): Begleitgeraet ueber Knoten hatte noch kein Mikrofon - Spur an die Ton-Beine
        setMic(c, true);
      }).catch(function (e) { HK.toast(mediaError(e, false)); });
      return;
    }
    c.mic = !!on;
    (c.local ? c.local.getAudioTracks() : []).forEach(function (t) { t.enabled = c.mic; });
    msMic(c.mic);
    micWatch(c); drawCtl(c); stateAll(c);
    if (c.horn && c.horn.self) c.horn.self.box.classList.toggle('speaking', hornSelfSpeaking(c));   // 2459: eigene Kachel sofort
    else if (c.meshOn && c.mt) Object.keys(c.mt.els).forEach(function (k) {                          // 2472: auch im Mesh
      var E = c.mt.els[k]; if (E.t.me) E.box.classList.toggle('speaking', tileSpeaking(c, c.mt, E.t));
    });
  }
  // 2.5 (Bugs-DB 2198): Media Session setMicrophoneActive nur aus einer Nutzergeste. WebKit (Safari, Mac-Huelle) schaltet
  // mit false die Aufnahme der Seite selbst stumm (Spur muted) und lehnt true ohne Geste ab (Promise mit InvalidStateError) -
  // eine Uebernahme per Timer (hoCheck) bliebe sonst stumm. Chrome nutzt den Wert nur fuer die Anzeige (Bild-im-Bild).
  // Mac-Huelle (Faehigkeit mic): beim Einschalten zusaetzlich nativ freigeben (WKWebView, ohne Geste).
  function gesture() { var u = navigator.userActivation; return !!(u && u.isActive); }
  function msMic(on) {
    if (on && HK.host && HK.host.micActive) HK.host.micActive();
    var ms = navigator.mediaSession;
    if (!ms || typeof ms.setMicrophoneActive !== 'function' || !gesture()) return;
    try { var p = ms.setMicrophoneActive(!!on); if (p && typeof p.catch === 'function') p.catch(function () {}); } catch (e) { /* egal */ }
  }
  // Mikrofon soll an sein, die Aufnahme liefert aber nichts (Spur muted: Browser/System hat sie stummgeschaltet)
  function micStuck(c) {
    c = roomOf(c);
    var a = c && c.mic && !c.companion && c.local ? c.local.getAudioTracks()[0] : null;
    return !!(a && a.readyState === 'live' && a.enabled && a.muted);
  }
  // Pruefer pruef-mic (Auflage 1): Freigeben per Klick wirkt nur in WebKit (setMicrophoneActive) bzw. in der Mac-Huelle
  // (Faehigkeit mic). Anderswo (Chrome/Firefox: Spur muted durch System, Geraetewechsel, Unterbrechung) zeigt der Knopf
  // ehrlich "stumm", schaltet beim Klick aber wie gewohnt - kein Hinweis, der nichts bewirkt.
  function micFreeable() {
    var ms = navigator.mediaSession;
    return !!(ms && typeof ms.setMicrophoneActive === 'function') || !!(HK.host && HK.host.has && HK.host.has('mic'));
  }
  function micHint(c) { return micStuck(c) && micFreeable(); }
  // Was wirklich gesendet wird - fuer Anzeige und Zustand ans Gegenueber (ehrlich: haengt die Aufnahme, "stumm")
  function micOn(c) { c = roomOf(c); return !!(c && c.mic) && !micStuck(c); }
  // Stumm/Frei der eigenen Mikrofon-Spur beobachten (einmal je Spur)
  function micWatch(c) {
    var R = roomOf(c);
    (R && R.local ? R.local.getAudioTracks() : []).forEach(function (t) {
      if (t._mw) return; t._mw = true;
      var upd = function () {
        if (!live(R) || !R.local || R.local.getAudioTracks().indexOf(t) < 0) return;
        if (micStuck(R)) { diagEv(R, 'mic-stuck', ''); msMic(true); }
        drawCtl(R); drawInfo(R);
        clearTimeout(R.micT); R.micT = setTimeout(function () { if (live(R)) stateAll(R); }, 400);   // entprellt (Bluetooth-Wechsel)
      };
      t.addEventListener('mute', upd); t.addEventListener('unmute', upd);
    });
  }
  // Klick auf "Mikrofon antippen, um es freizugeben" bzw. den Mikrofon-Knopf (Nutzergeste): Aufnahme wieder aktiv
  function micFree(c) {
    var R = roomOf(c), ms = navigator.mediaSession;
    if (HK.host && HK.host.micActive) HK.host.micActive();
    if (ms && typeof ms.setMicrophoneActive === 'function') {
      try { var p = ms.setMicrophoneActive(true); if (p && typeof p.catch === 'function') p.catch(function () {}); } catch (e) { /* egal */ }
    }
    drawCtl(R);
  }
  // Wiedergabe an/aus (Begleitgeraet: aus, damit es im selben Raum nicht rueckkoppelt)
  function setSpk(c, on) {
    c = roomOf(c); c.spkOut = !!on;
    each(c, function (L) { var E = els(L); if (E && E.ra) E.ra.muted = !c.spkOut; playAudio(L); });
    if (c.ui) c.ui.ra.muted = !c.spkOut;
    hornSpk(c);
    if (!c.horn) each(c, function (L) { if (L.peer && L.peer.me && L.connected) stateOut(L); });   // Echo-Schutz der eigenen Geraete
    drawCtl(c);
  }
  function toggleCam(c) {
    c = roomOf(c);
    if (c.cam) {
      c.cam.stop(); if (c.local) c.local.removeTrack(c.cam); c.cam = null;
      each(c, function (L) { var snd = L.pc && videoSender(L); if (snd && (!c.screen || L.scrMode === 'track')) snd.replaceTrack(null); });
      hornCam(c);
      drawMedia(c); drawCtl(c); stateAll(c); return;
    }
    navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' } }).then(function (s) {
      if (!live(c)) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      c.cam = s.getVideoTracks()[0];
      if (!c.local) c.local = new MediaStream();
      c.local.addTrack(c.cam);
      each(c, function (L) {
        var snd = L.pc && videoSender(L);
        if (snd && (!c.screen || L.scrMode === 'track')) snd.replaceTrack(c.cam).then(function () { delete L.rates.video; applyRates(L); });
      });
      hornCam(c);
      drawMedia(c); drawCtl(c); stateAll(c);
    }).catch(function (e) { HK.toast(mediaError(e, true)); });
  }
  // --- 2.4 E3: Bildschirm teilen ------------------------------------------------------------------------------------
  // Betriebsart B ('track'): eigene Videospur ueber Neuverhandlung, die Kamera bleibt (gedrosselt). A ('replace', 2.1/2.3
  // und E0-Gegenstellen ohne screen2): replaceTrack auf dem Kamera-Sender wie bisher.
  function hintOff() { try { return localStorage.getItem('saga-screen-hint') === '0'; } catch (e) { return false; } }
  function toggleScreen(c) {
    c = roomOf(c);
    // Messreihe rang345: in den ersten ~1-2 s nach dem Beitritt tat der Knopf still nichts - jetzt mit Hinweis
    if ((!c.horn && !links(c).some(function (L) { return L.pc && videoSender(L); })) || (c.horn && !c.horn.cur)) {
      HK.toast(T('Die Verbindung steht noch nicht – bitte gleich noch einmal versuchen.')); return;
    }
    if (c.screen) { stopScreen(c); return; }
    if (hintOff()) { pickScreen(c); return; }
    screenHint(c);
  }
  // Einmaliger Hinweis vor dem ersten Teilen (je Geraet abschaltbar). Der Knopf "Bildschirm waehlen" ist die Bedienung,
  // die der Browser fuer getDisplayMedia verlangt.
  function screenHint(c) {
    if (!c.ui || c.ui.hint) return;
    var box = el('div', 'cl-hint'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', T('Bildschirm teilen'));
    box.appendChild(el('b', null, T('Bildschirm teilen')));
    var grpH = roomOf(c).kind === 'group' && !roomOf(c).dm;   // Gruppe: alle im Anruf sehen es
    box.appendChild(el('p', null, grpH ? T('Alles, was in der Auswahl sichtbar ist, sehen alle im Anruf – auch Benachrichtigungen, Passwörter und andere Fenster oder Chats.')
      : T('Alles, was in der Auswahl sichtbar ist, sieht dein Gegenüber – auch Benachrichtigungen, Passwörter und andere Fenster oder Chats.')));
    box.appendChild(el('p', 'cl-hint-s', T('Nichts wird aufgezeichnet oder auf dem Server gespeichert. Teile am besten nur ein Fenster oder einen Tab.')));
    var lab = el('label', 'cl-hint-c'), cb = el('input'); cb.type = 'checkbox'; lab.appendChild(cb); lab.appendChild(document.createTextNode(' ' + T('Nicht mehr anzeigen')));
    box.appendChild(lab);
    var row = el('div', 'cl-hint-b');
    var close = function () { box.remove(); if (c.ui) c.ui.hint = null; };
    row.appendChild(btn(T('Abbrechen'), 'cl-pill cl-hint-no', close));
    row.appendChild(btn(T('Bildschirm wählen'), 'cl-pill cl-hint-go', function () {
      if (cb.checked) { try { localStorage.setItem('saga-screen-hint', '0'); } catch (e) { /* privat */ } }
      close(); if (live(c) && !c.done) pickScreen(c);
    }));
    box.appendChild(row);
    c.ui.w.appendChild(box); c.ui.hint = box;
    var go = box.querySelector('.cl-hint-go'); if (go) go.focus({ preventScroll: true });
  }
  function displayMedia() {
    var md = navigator.mediaDevices;
    // Systemton (Chromium: Tab-Ton, unter Windows/ChromeOS auch der ganze Systemton) - wo der Browser es kann
    var full = { video: { frameRate: { max: 15 }, width: { max: 1920 }, height: { max: 1080 } },
                 audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, restrictOwnAudio: true },
                 systemAudio: 'include', selfBrowserSurface: 'exclude', surfaceSwitching: 'include', monitorTypeSurfaces: 'include' };
    return md.getDisplayMedia(full).catch(function (e) {
      if (e && e.name === 'TypeError') return md.getDisplayMedia({ video: true });    // aeltere Browser: ohne Zusatzwuensche
      throw e;
    });
  }
  function pickScreen(c) {
    displayMedia().then(function (s) {
      if (!live(c) || c.done || c.screen) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      var v = s.getVideoTracks()[0]; if (!v) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      c.screen = v; c.scrStream = s; c.shareStarts += 1;
      c.screen.onended = function () { if (live(c) && c.screen === v) stopScreen(c); };
      try { c.screen.contentHint = 'detail'; } catch (e) { /* aeltere Browser */ }
      var at = s.getAudioTracks()[0];
      if (at) mixOn(c, at);
      each(c, function (L) { screenOn(L); });            // 2.4: je Verbindung die Betriebsart nach ihren Faehigkeiten
      hornScreen(c);                                    // 2.5: ueber den Knoten (eigener Sender je Bild-Leitung)
      drawMedia(c); drawCtl(c); drawShare(c);
    }).catch(function (e) { if (e && e.name !== 'NotAllowedError' && e.name !== 'AbortError') HK.toast(T('Bildschirm teilen nicht möglich: {err}', { err: e.message })); });
  }
  // Bildschirm auf einer Verbindung einsetzen (auch fuer eine spaeter hinzukommende): B (eigene Spur) bzw. A (replaceTrack)
  function screenOn(L) {
    var R = roomOf(L);
    if (!R.screen || !L.pc || !videoSender(L) || L.scrMode) return;
    L.scrMode = canScreen2(L) && L.established ? 'track' : 'replace';
    if (L.scrMode === 'track') { screenTrackOn(L); stateLater(L); }
    else { videoSender(L).replaceTrack(R.screen).then(function () { delete L.rates.video; applyRates(L); }); stateOut(L); }
  }
  // Betriebsart B: vorhandene Bildschirm-m-Zeile wiederverwenden (eigene oder vom Gegenueber angelegte, Rolle "screen") -
  // so waechst das SDP nicht bei jedem Teilen; sonst neuen Transceiver anlegen. Beides loest negotiationneeded aus.
  function screenTrackOn(c) {
    var tr = c.scrTr;
    if (!tr) {
      c.pc.getTransceivers().some(function (x) {
        if (x !== c.camTr && x.mid != null && c.peerTracks[x.mid] === 'screen' && x.receiver.track && x.receiver.track.kind === 'video') { tr = x; return true; }
        return false;
      });
    }
    if (tr) {
      c.scrTr = tr;
      tr.sender.replaceTrack(c.screen).then(function () { delete c.rates.screen; applyRates(c); });
      if (tr.sender.setStreams) tr.sender.setStreams(c.scrStream);
      tr.direction = 'sendrecv';
    } else {
      c.scrTr = c.pc.addTransceiver(c.screen, { direction: 'sendrecv', streams: [c.scrStream] });
      delete c.rates.screen;
    }
    delete c.rates.video;                                          // Kamera daneben drosseln
    applyRates(c);
  }
  function stopScreen(c) {
    c = roomOf(c);
    var v = c.screen;
    if (v) { v.onended = null; v.stop(); }
    if (c.scrStream) c.scrStream.getTracks().forEach(function (t) { t.stop(); });
    mixOff(c);
    c.screen = null; c.scrStream = null; c.camPaused = false;
    each(c, screenOff);
    hornScreen(c);
    drawMedia(c); drawCtl(c); drawShare(c);
  }
  function screenOff(c) {
    var mode = c.scrMode;
    c.scrMode = '';
    if (c.pc && mode === 'track' && c.scrTr) {
      // Spur weg, Richtung "nur empfangen": teilt das Gegenueber nicht, ist die m-Zeile danach inaktiv (bleibt fuer das
      // naechste Teilen bestehen). Die Richtungsaenderung loest die Neuverhandlung aus.
      c.scrTr.sender.replaceTrack(null);
      c.scrTr.direction = 'recvonly';
      delete c.rates.screen; delete c.rates.video;
      if (c.applied) delete c.applied.screen;
      applyRates(c);
      stateLater(c);
    } else {
      var snd = c.pc && videoSender(c);
      if (snd) snd.replaceTrack(c.cam || null).then(function () { delete c.rates.video; applyRates(c); });
    }
    if (!c.stateDue) stateOut(c);
  }
  // Zustand nach der Neuverhandlung senden (screen_mid steht erst nach setLocalDescription fest); offerNow schickt ihn
  // direkt nach dem Angebot, sonst spaetestens nach 3 s
  function stateLater(c) {
    c.stateDue = true;
    setTimeout(function () { if (live(c) && c.stateDue) { c.stateDue = false; stateOut(c); } }, 3000);
  }
  // Systemton in die Tonspur mischen (Mikrofon + Ton der Quelle). Stumm schaltet weiter nur das Mikrofon.
  function mixOn(c, at) {
    c = roomOf(c);
    var ctx = audioCtx(), mic = c.local && c.local.getAudioTracks()[0];
    if (!ctx || !ctx.createMediaStreamDestination) return;
    try {
      var dst = ctx.createMediaStreamDestination(), nodes = [];
      if (mic) { var a = ctx.createMediaStreamSource(new MediaStream([mic])); a.connect(dst); nodes.push(a); }
      var b = ctx.createMediaStreamSource(new MediaStream([at])); b.connect(dst); nodes.push(b);
      var out = dst.stream.getAudioTracks()[0];
      c.mix = { dst: dst, nodes: nodes, out: out, src: at };
      each(c, function (L) { var snd = L.pc && audioSender(L); if (snd) snd.replaceTrack(out).then(function () { delete L.rates.audio; applyRates(L); }); });
    } catch (e) { c.mix = null; }
  }
  function mixOff(c) {
    c = roomOf(c);
    var m = c.mix; if (!m) return;
    c.mix = null;
    var mic = c.local && c.local.getAudioTracks()[0];
    each(c, function (L) {
      var snd = L.pc && audioSender(L);
      if (snd) snd.replaceTrack(mic || null).then(function () { delete L.rates.audio; applyRates(L); }).catch(function () {});
    });
    m.nodes.forEach(function (n) { try { n.disconnect(); } catch (e) { /* egal */ } });
    try { m.out.stop(); } catch (e) { /* egal */ }
  }
  // -> Promise: true, wenn der Server das Ende bestaetigt hat (bzw. der Anruf dort schon vorbei ist), sonst false
  // (2.6: "Beenden und annehmen" nimmt erst danach an)
  function hangup(c) {
    c = roomOf(c);
    if (!live(c)) return Promise.resolve(true);
    if (!c.ending) each(c, function (L) { if (L.established && peerCan(L, 'bye')) sendSignal(L, { t: 'bye', reason: 'hangup' }); });
    // 2.4: mit device - Begleitgeraet bzw. Gruppe: nur dieses Geraet verlaesst den Anruf; Hauptgeraet (1:1): Ende fuer alle
    var p = c.id && !c.ending ? api('POST', '/api/calls/' + c.id + '/end', { reason: 'hangup', connected: anyConn(c), device: myDev().id })
      .then(function () { return true; }, function (e) { return !!(e && (e.status === 404 || e.status === 409)); }) : Promise.resolve(true);
    finish(c, anyConn(c) ? T('Anruf beendet · {d}', { d: durNow(c) }) : T('Anruf beendet'));
    return p;
  }
  function anyConn(c) { return !!roomOf(c).since; }
  // 2.5 (Testrunde Web Nr. 075/089): Dauer fuer alle gleich und passend zum Chat-Eintrag - ab dem Beginn des Gespraechs
  // laut Server (answered, umgerechnet mit seiner Uhr "now"), nicht ab dem eigenen Verbinden; immer aus Zeitstempeln
  function callT0(R, k) {
    if (!k || typeof k.answered !== 'number' || typeof k.now !== 'number') return;
    var t = k.answered * 1000 + (Date.now() - k.now * 1000);
    if (t <= Date.now()) R.t0s = t;
  }
  // Bughunt W09: angezeigt wird ab answered laut Server, sobald bekannt - auch wenn das eigene Verbinden frueher lag (Anrufer
  // ueber einen Knoten ist schon waehrend des Klingelns verbunden und zaehlte sonst die Klingelzeit mit); R.since bleibt
  // das eigene "verbunden" (anyConn)
  function sinceOf(R) {
    R = roomOf(R);
    return R.since && R.t0s ? R.t0s : R.since;
  }
  function durNow(R) { return dur((Date.now() - (sinceOf(R) || Date.now())) / 1000); }
  // Laufende Dauer jede Sekunde nachfuehren (die Zeile selbst zeichnet sonst nur der Statistik-Takt, unter Last seltener)
  setInterval(function () {
    var R = C; if (!R || R.done || !R.ui || !sinceOf(R)) return;
    var t = durNow(R), P = primary(R);
    [R.ui.info, P && P.ui && P.ui.info].forEach(function (i) {
      if (!i) return;
      // auch die Dauer im Kopf des Knoten-Anrufs (.cl-head .cl-dur)
      [].forEach.call(i.querySelectorAll('span'), function (x) { if (!x.children.length && /^(\d+:)?\d+:\d\d$/.test(x.textContent)) x.textContent = t; });
    });
  }, 1000);
  function fail(c, msg, reason) {
    if (!live(c)) return;
    if (c.room || c.established && !c.ending && (roomOf(c).kind === 'group' || links(c).length > 1)) {   // 2.4: nur diese Verbindung
      dropLink(c, msg || '');
      return;
    }
    if (c.id && !c.ending) api('POST', '/api/calls/' + c.id + '/end', { reason: reason === 'failed' ? 'failed' : 'hangup', connected: anyConn(c),
                                                                    device: bridge() ? myDev().id : undefined }).catch(function () {});
    finish(c, msg || T('Anruf beendet'), 'error');
  }
  function securityFail(c) {
    if (c && c.peer && c.peer.name && (c.room || links(c).length > 1)) HK.toast(T('{name}: Sicherheitsprüfung fehlgeschlagen – Verbindung getrennt.', { name: c.peer.name }));
    fail(c, T('Sicherheitsprüfung fehlgeschlagen: Die Signatur bzw. der Schlüssel der Gegenseite passt nicht. Der Anruf wurde abgebrochen – möglicherweise versucht jemand mitzuhören. Prüfe die Sicherheitsnummer im Chat.'), 'failed');
  }
  function remoteEnded(c, d) {
    c = roomOf(c);
    if (!live(c)) return;
    var r = d.reason, name = c.peer.name || '';
    var msg = r === 'declined' ? (c.role === 'caller' ? T('{name} hat abgelehnt.', { name: name }) : T('Abgelehnt.'))
      : r === 'busy' ? T('Besetzt – {name} telefoniert gerade.', { name: name })
      : r === 'timeout' ? (c.role === 'caller' ? T('{name} hat nicht abgenommen.', { name: name })
        : !c.ready ? T('Der Anruf ist abgelaufen, bevor Mikrofon/Kamera freigegeben waren – bitte zurückrufen.') : T('Verpasster Anruf.'))
      : r === 'cancelled' ? T('{name} hat aufgelegt.', { name: name })
      : r === 'lost' ? T('Verbindung verloren.')
      : r === 'failed' ? T('Die Verbindung kam nicht zustande.')
      : anyConn(c) ? T('Anruf beendet · {d}', { d: durNow(c) }) : T('Anruf beendet');
    c.ending = true;
    finish(c, msg, r === 'hangup' || !r ? '' : 'info');
  }
  function finish(c, msg, kind) {
    c = roomOf(c);
    if (c.done) return;
    c.done = true; c.ending = true;
    diagFlush(c, true);
    clearInterval(c.alive); clearInterval(c.statsT); clearInterval(c.spkT); clearTimeout(c.hoT);
    if (c.horn) hornStop(c);
    links(c).concat([c]).forEach(function (L) {
      clearTimeout(L.outT); clearTimeout(L.connT); clearTimeout(L.failT); clearTimeout(L.discT);
      if (L !== c) { try { if (L.pc) L.pc.close(); } catch (e) { /* schon zu */ } L.gone = true; if (L.tile) { L.tile.box.remove(); L.tile = null; } }
    });
    pipClose(c); mediaSession(null);
    stopTone(); if (kind !== 'error' && c.ready) playTone('end');
    mixOff(c);
    [c.local, c.screen && { getTracks: function () { return [c.screen]; } }, c.scrStream].forEach(function (s) { if (s) s.getTracks().forEach(function (t) { t.stop(); }); });
    if (c.cam) c.cam.stop();
    try { if (c.pc) c.pc.close(); } catch (e) { /* schon zu */ }
    if (C === c) C = null;
    holdFree(c);                                       // 2.6: Anklopf-/stille Leisten im Fenster (waiting1)
    if (c.ui) {
      status(c, msg || '', kind === 'error');
      // vorbei: keine Laufzeit/Verbindungsangaben und kein schwarzes Eigenbild mehr
      c.ui.info.textContent = ''; c.ui.un.hidden = true; if (c.ui.sink) c.ui.sink.remove();
      c.ui.lv.srcObject = null; c.ui.sv.hidden = true; c.ui.sv.classList.remove('live'); c.ui.w.classList.remove('has-video', 'screen', 'peer-muted', 'peer-screen', 'has-small', 'cl-spkring');
      c.ui.rv2.srcObject = null; c.ui.share.hidden = true; if (c.ui.hint) { c.ui.hint.remove(); c.ui.hint = null; }
      c.ui.w.classList.remove('mesh'); c.ui.grid.textContent = '';
      c.ui.ctl.textContent = '';
      c.ui.ctl.appendChild(btn(T('Schließen'), 'cl-pill', function () { closeWin(c); }));
      // Rang 2 (T1): das beendete Fenster bleibt 3,5 s stehen - die Leiste "Hierher übernehmen" liegt dann darueber
      // (calls.css .cl-done), sonst ging der schnelle Rueckwechsel erst nach dem Schliessen (gemessen ~2,4 s spaeter)
      c.ui.w.classList.add('cl-done');
      if (kind !== 'error') setTimeout(function () { closeWin(c); }, 3500);
    } else if (msg) HK.toast(msg);
    if (location.hash.indexOf('#call-') === 0) history.replaceState(null, '', location.pathname);
    if (window.HKChat && window.HKChat.callApi && c.chat_id) window.HKChat.callApi.refresh(c.chat_id);
    runCheck();                                        // 2.4: laeuft der Anruf auf anderen Geraeten weiter -> Leiste
  }

  // 2.5: eigenes Bild - in eine Ecke ziehen (rastet ein; Klassen self-c0..3 am Fenster) und per Klick/Enter zur kleinen
  // Blase verkleinern bzw. wieder vergroessern. Beides merkt sich der Browser fuer alle Anrufe (ohne Wahl: wie bisher).
  function selfInitial() {
    var u = document.getElementById('hk-user'), n = document.body.dataset.name || (u && u.dataset.name) || meName() || '?';
    return String(n).trim().charAt(0).toUpperCase() || '?';
  }
  function selfPrefs() { try { return JSON.parse(localStorage.getItem('saga-call-self') || '{}') || {}; } catch (e) { return {}; } }
  function selfSave(p) { try { localStorage.setItem('saga-call-self', JSON.stringify(p)); } catch (e) { /* privat */ } }
  function selfApply(w, lv) {
    var p = selfPrefs();
    [0, 1, 2, 3].forEach(function (i) { w.classList.toggle('self-c' + i, p.corner === i); });
    w.classList.toggle('self-min', !!p.hidden);
    if (C && C.ui && C.ui.w === w) selfFit(C);
    lv = lv || w.querySelector('.cl-local');          // beim Aufbau haengt das Bild noch nicht im Fenster (D05)
    if (lv) {
      var l = p.hidden ? T('Eigenes Bild zeigen') : T('Klicken: eigenes Bild verkleinern · Doppelklick: Größe · Ziehen: verschieben');
      lv.title = l; lv.setAttribute('aria-label', l);        // Tooltip und Vorlesetext gleich (D06)
    }
  }
  // 2.5: verkleinertes Anruffenster frei verschieben (Maus/Finger auf freier Flaeche, nicht auf Knoepfen oder dem eigenen
  // Bild); die Stelle merkt sich der Browser, beim Vergroessern gilt wieder das volle Fenster.
  function smallPrefs() { try { return JSON.parse(localStorage.getItem('saga-call-small') || 'null'); } catch (e) { return null; } }
  function smallPos(w) {
    var p = smallPrefs(), on = w.classList.contains('small') && p && isFinite(p.x) && isFinite(p.y);
    if (!on) { ['left', 'top', 'right', 'bottom'].forEach(function (k) { w.style[k] = ''; }); return; }
    var r = w.getBoundingClientRect(), W = r.width || 360, H = r.height || 260, m = 8;
    var x = Math.max(m, Math.min(window.innerWidth - W - m, p.x)), y = Math.max(m, Math.min(window.innerHeight - H - m, p.y));
    w.style.left = x + 'px'; w.style.top = y + 'px'; w.style.right = 'auto'; w.style.bottom = 'auto';
  }
  function smallDrag(w) {
    var d = null, NO = 'button,a,input,select,textarea,.cl-local,[role="menu"],.menu,.cl-grid[data-scroll="1"]';
    w.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || !w.classList.contains('small') || (e.target.closest && e.target.closest(NO))) return;
      var r = w.getBoundingClientRect(); d = { sx: e.clientX, sy: e.clientY, x: r.left, y: r.top, moved: false, id: e.pointerId };
    });
    w.addEventListener('pointermove', function (e) {
      if (!d || e.pointerId !== d.id) return;
      var dx = e.clientX - d.sx, dy = e.clientY - d.sy;
      if (!d.moved && Math.abs(dx) + Math.abs(dy) < 5) return;
      if (!d.moved) { d.moved = true; w.classList.add('dragging'); try { w.setPointerCapture(e.pointerId); } catch (x) { /* egal */ } }
      var r = w.getBoundingClientRect(), m = 8;
      var x = Math.max(m, Math.min(window.innerWidth - r.width - m, d.x + dx)), y = Math.max(m, Math.min(window.innerHeight - r.height - m, d.y + dy));
      w.style.left = x + 'px'; w.style.top = y + 'px'; w.style.right = 'auto'; w.style.bottom = 'auto';
    });
    function end() {
      if (!d) return; var was = d.moved; d = null; w.classList.remove('dragging');
      if (!was) return;
      var r = w.getBoundingClientRect();
      try { localStorage.setItem('saga-call-small', JSON.stringify({ x: Math.round(r.left), y: Math.round(r.top) })); } catch (x) { /* privat */ }
      var stop = function (ev) { ev.stopPropagation(); ev.preventDefault(); };      // der Klick nach dem Ziehen loest nichts aus
      w.addEventListener('click', stop, { capture: true, once: true });
      setTimeout(function () { w.removeEventListener('click', stop, true); }, 0);
    }
    w.addEventListener('pointerup', end); w.addEventListener('pointercancel', end);
    window.addEventListener('resize', function () { if (w.isConnected) smallPos(w); });
  }
  function selfPip(w, lv) {
    lv.tabIndex = 0; lv.setAttribute('role', 'button');
    var start = null, moved = false;
    lv.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      start = { x: e.clientX, y: e.clientY }; moved = false;
      try { lv.setPointerCapture(e.pointerId); } catch (x) { /* egal */ }
    });
    lv.addEventListener('pointermove', function (e) {
      if (!start) return;
      var dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 6) return;
      moved = true; lv.classList.add('dragging'); lv.style.translate = dx + 'px ' + dy + 'px';
    });
    function end(e) {
      if (!start) return;
      var was = moved; start = null; lv.classList.remove('dragging'); lv.style.translate = '';
      var p = selfPrefs();
      if (was) {
        var wr = w.getBoundingClientRect(), cx = e.clientX, cy = e.clientY;     // der Zeiger zaehlt
        p.corner = (cx < wr.left + wr.width / 2 ? 0 : 1) + (cy < wr.top + wr.height / 2 ? 0 : 2);
      } else {                                         // 2.5: Klick verkleinert zur Blase - erst nach kurzer Pause (Doppelklick = Groesse)
        clearTimeout(lv._clk);
        lv._clk = setTimeout(function () { var q = selfPrefs(); q.hidden = !q.hidden; selfSave(q); selfApply(w, lv); }, 300);
        return;
      }
      selfSave(p); selfApply(w, lv);
    }
    // 2.5 (MEETING-SPEC §7): Doppelklick/-tippen schaltet die Groesse S -> M -> L (gespeichert je Geraet)
    lv.addEventListener('dblclick', function (e) {
      e.preventDefault(); clearTimeout(lv._clk);
      var p = selfPrefs(); p.size = p.size === 'S' ? 'M' : p.size === 'L' ? 'S' : 'L'; p.hidden = false;
      selfSave(p); selfApply(w, lv); if (C && C.ui && C.ui.sv === lv) selfFit(C);
    });
    lv.addEventListener('pointerup', end);
    lv.addEventListener('pointercancel', function () { start = null; lv.classList.remove('dragging'); lv.style.translate = ''; });
    lv.addEventListener('keydown', function (e) {
      var p = selfPrefs();
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); p.hidden = !p.hidden; }
      else if (e.key === '+' || e.key === '-') { e.preventDefault(); var o = ['S', 'M', 'L'], i = o.indexOf(p.size || 'M'); p.size = o[Math.max(0, Math.min(2, i + (e.key === '+' ? 1 : -1)))]; }
      else if (/^Arrow/.test(e.key)) {                     // Tastatur: Pfeile verschieben in die Ecke
        e.preventDefault(); var c = p.corner == null ? 3 : p.corner;
        if (e.key === 'ArrowLeft') c = c & 2; else if (e.key === 'ArrowRight') c = (c & 2) | 1;
        else if (e.key === 'ArrowUp') c = c & 1; else c = (c & 1) | 2;
        p.corner = c;
      } else return;
      selfSave(p); selfApply(w, lv);
    });
    selfApply(w, lv);
  }

  // --- Anruffenster --------------------------------------------------------------------------------------------------
  function win(c) {
    var w = el('div', 'cl-win'); w.setAttribute('role', 'dialog'); w.setAttribute('aria-modal', 'false'); w.setAttribute('aria-label', T('Anruf'));
    var stage = el('div', 'cl-stage');
    var rv = el('video', 'cl-remote'); rv.autoplay = true; rv.muted = true; rv.playsInline = true; rv.setAttribute('playsinline', '');   // Ton: <audio>
    var ra = el('audio', 'cl-raudio'); ra.autoplay = true;
    ra.addEventListener('playing', function () { if (c.audioBlocked) { c.audioBlocked = false; c.snd = ''; drawInfo(c); } });
    var who = el('div', 'cl-who'), lv = el('video', 'cl-local-v'); lv.autoplay = true; lv.muted = true; lv.playsInline = true; lv.setAttribute('playsinline', '');
    // Design-Runde 09: eigenes Bild als Rahmen (.cl-local) um das Video - Platzhalter mit der Initiale, bis das Bild laeuft
    // bzw. solange die Kamera aus ist, und Etikett "Du" / "Du · Kamera aus" unten rechts (nicht gespiegelt)
    var sv = el('div', 'cl-local'), sph = el('div', 'cl-self-ph', selfInitial()), slb = el('div', 'cl-self-lbl', T('Du'));
    sv.hidden = true; sph.setAttribute('aria-hidden', 'true'); slb.setAttribute('aria-hidden', 'true');
    sv.appendChild(lv); sv.appendChild(sph); sv.appendChild(slb);
    lv.addEventListener('playing', function () { if (lv.srcObject) sv.classList.add('live'); });
    lv.addEventListener('emptied', function () { sv.classList.remove('live'); });
    // E3: zweites Fernbild (nur noch ohne Meeting-Logik; 2.5: Kamera und Bildschirm sind getrennte Kacheln, kein Tauschen)
    var rv2 = el('video', 'cl-remote2'); rv2.autoplay = true; rv2.muted = true; rv2.playsInline = true; rv2.setAttribute('playsinline', '');
    // 2.4 E4/E5: Kachelansicht ueber den Knoten (horn) - je Geraet eine Kachel
    var grid = el('div', 'cl-grid'); grid.setAttribute('role', 'list'); grid.setAttribute('aria-label', T('Teilnehmende'));
    // 2.5 Meeting-Ansicht (Mesh): Buehne, Streifen, Galerie mit Seiten, Hinweis-Chip, Zoom-Chip
    var meet = el('div', 'cl-meet'), mbig = el('div', 'cl-mbig'), mstrip = el('div', 'cl-mstrip'), mgrid = el('div', 'cl-mgrid');
    mbig.setAttribute('role', 'region'); mstrip.setAttribute('role', 'list'); mgrid.setAttribute('role', 'list');
    var pager = el('div', 'cl-pager'), pgT = el('span', 'cl-pg-t'); pager.hidden = true;
    var pgPrev = btn('‹', 'cl-pg cl-pg-prev', function () { meetPage(c, -1); }, T('Vorige Seite') + ' ([)');
    var pgNext = btn('›', 'cl-pg cl-pg-next', function () { meetPage(c, 1); }, T('Nächste Seite') + ' (])');
    pager.appendChild(pgPrev); pager.appendChild(pgT); pager.appendChild(pgNext);
    var mchip = el('div', 'cl-mchip'), mchipT = el('span', 'cl-mchip-t'); mchip.hidden = true;
    mchip.appendChild(mchipT);
    mchip.appendChild(btn(icon('x'), 'cl-mini cl-mchip-x', function () { var R = roomOf(c), k = mchip.dataset.key; if (k) mtOf(R).chipOff[k] = true; mchip.hidden = true; }, T('Hinweis schließen')));
    var zchip = el('div', 'cl-zchip'), zchipT = el('span'); zchip.hidden = true; zchip.appendChild(zchipT);
    zchip.appendChild(btn(T('Zurücksetzen'), 'cl-pill cl-zchip-r', function () { meetZoom(roomOf(c), 1); }));
    var handle = btn('›', 'cl-mini cl-mhandle', function () { mtSet('saga-call-strip', mtPref('saga-call-strip', '0') === '1' ? '0' : '1'); drawTiles(roomOf(c)); }, T('Streifen ein-/ausklappen'));
    var mnov = btn('', 'cl-pill cl-mnov', function () { mtSet('saga-call-novideo', '1'); drawTiles(roomOf(c)); }, T('Kacheln ohne Video zeigen')); mnov.hidden = true;
    mbig.appendChild(mchip); mbig.appendChild(zchip);
    meet.appendChild(mbig); meet.appendChild(mstrip); meet.appendChild(mgrid); meet.appendChild(handle); meet.appendChild(pager); meet.appendChild(mnov);
    [mstrip, mgrid].forEach(function (lst) {
      lst.addEventListener('keydown', function (e) {           // Pfeiltasten innerhalb der Liste (Roving-Tabindex)
        if (!/^Arrow/.test(e.key) || !e.target.classList.contains('cl-tile')) return;
        var kids = [].slice.call(lst.children), i = kids.indexOf(e.target), d = e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1;
        var n = kids[Math.max(0, Math.min(kids.length - 1, i + d))];
        if (n && n !== e.target) { e.preventDefault(); e.target.tabIndex = -1; n.tabIndex = 0; n.focus(); }
      });
    });
    stage.appendChild(rv); stage.appendChild(ra); stage.appendChild(who); stage.appendChild(rv2); stage.appendChild(grid); stage.appendChild(meet); stage.appendChild(sv);
    selfPip(w, sv);
    lv.addEventListener('resize', function () { selfFit(c); });
    lv.addEventListener('loadedmetadata', function () { selfFit(c); });
    var top = el('div', 'cl-top'), info = el('div', 'cl-info'), st = el('div', 'cl-status'); st.setAttribute('role', 'status');
    var mini = btn(icon('shrink'), 'cl-mini cl-shrink', function () { w.classList.toggle('small'); smallPos(w); selfFit(c); idleCheck(c); }, T('Kleiner/größer'));
    smallDrag(w);
    // 2.5: Vollbild (F) - links vom Verkleinern
    var full = btn(icon('full'), 'cl-mini cl-full', function () { meetFull(roomOf(c)); }, T('Vollbild') + ' (F)');
    // 2.4: Bild-im-Bild - nur, wo der Browser es kann (Document-PiP mit eigenen Knoepfen, sonst Video-PiP)
    var pipB = btn(icon('pip'), 'cl-mini cl-pip', function () { togglePip(c); }, T('Bild-im-Bild'));
    pipB.hidden = true;
    rv.addEventListener('enterpictureinpicture', function () { pipSet(c, true); });
    rv.addEventListener('leavepictureinpicture', function () { if (!c.pipWin) pipSet(c, false); });
    // Bughunt D14: Knoepfe oben rechts als eigene Gruppe ausserhalb des Flusses - Titel/Dauer/Angaben stehen so in der
    // Fenstermitte (calls.css .cl-tb, --tbw)
    var tb = el('div', 'cl-tb');
    tb.appendChild(pipB); tb.appendChild(full); tb.appendChild(mini);
    top.appendChild(info); top.appendChild(tb);
    if (window.ResizeObserver) new ResizeObserver(function () { top.style.setProperty('--tbw', tb.offsetWidth + 'px'); }).observe(tb);
    var ctl = el('div', 'cl-ctl');
    var un = btn(T('Ton einschalten'), 'cl-pill cl-unmute', function () { playAudio(c); }, T('Der Browser hat den Ton blockiert – tippen, um ihn einzuschalten'));
    un.hidden = true;
    // 2.5 (Bugs-DB 2198): Aufnahme haengt stumm (WebKit ohne Nutzergeste) - ein Klick gibt sie frei
    var mf = btn(T('Mikrofon antippen, um es freizugeben'), 'cl-pill cl-micfree', function () { micFree(c); });
    mf.hidden = true;
    // E3: Leiste "Du teilst deinen Bildschirm" (rot) bzw. "… teilt den Bildschirm" (Empfaenger) - immer sichtbar beim Teilen
    var share = el('div', 'cl-share'); share.setAttribute('role', 'status'); share.hidden = true;
    var say = el('div', 'cl-say'); say.setAttribute('aria-live', 'polite'); say.setAttribute('role', 'status');   // Ansagen (§10)
    w.appendChild(stage); w.appendChild(top); w.appendChild(share); w.appendChild(un); w.appendChild(mf); w.appendChild(st); w.appendChild(ctl); w.appendChild(say);
    document.body.appendChild(w);
    c.ui = { w: w, rv: rv, rv2: rv2, ra: ra, lv: lv, sv: sv, slb: slb, who: who, info: info, st: st, ctl: ctl, un: un, mf: mf, pipB: pipB, share: share, hint: null, grid: grid, tb: tb,
             top: top, stage: stage, meet: meet, mbig: mbig, mstrip: mstrip, mgrid: mgrid, pager: pager, pgT: pgT, pgPrev: pgPrev, pgNext: pgNext,
             mchip: mchip, mchipT: mchipT, zchip: zchip, zchipT: zchipT, mnov: mnov, say: say, idle: false, over: false };
    idleInit(c); meetZoomInit(c);
    if (window.ResizeObserver) new ResizeObserver(function () { var R = roomOf(c); if (R.ui && R.meshOn) meetSoon(R); selfFit(R); }).observe(stage);
    mediaSession(c);
    unlockAudio(c);                                    // laeuft im Klick "Anrufen"/"Annehmen"
    bindRemote(c);
    drawPeer(c); drawCtl(c); drawInfo(c);
  }
  function closeWin(c) { if (c.ui) { c.ui.w.remove(); c.ui = null; } }
  function drawPeer(c) {
    c = roomOf(c);
    if (!c.ui) return;
    var p = c.kind === 'group' && !c.dm ? { name: c.title || T('Gruppenanruf'), avatar: null } : c.peer || {}, who = c.ui.who; who.textContent = '';
    var av = HK.avatarImg(el('span', 'cl-av cl-av-big', (p.name || '?').charAt(0).toUpperCase()), p.avatar, 96); av.setAttribute('aria-hidden', 'true');
    who.appendChild(av); who.appendChild(el('div', 'cl-name', p.name || p.username || ''));
  }
  function status(c, s, err) {
    if (c && c.tile) { c.tile.st.textContent = s || ''; c.tile.st.hidden = !s; meetSoon(roomOf(c)); return; }   // Kachel: Zustand dieser Verbindung
    var R = roomOf(c);
    if (c !== R && meshView(R)) return;
    if (s && !err && c === R && meshView(R) && links(R).some(function (L) { return L.connected; })) return;   // W10: nicht wieder "Verbinde …"
    if (R.ui) { R.ui.st.textContent = s || ''; R.ui.st.classList.toggle('err', !!err); R.ui.st.hidden = !s; }
  }
  // 2.4 (Testrunde W10): Zeile des Anruffensters ("Klingelt bei den anderen …", "Verbinde …") weg, sobald zu irgendeinem
  // Geraet Medien fliessen - den Zustand je Verbindung zeigen dann die Kacheln (Gruppen-/Mehrgeraete-Ansicht).
  function roomSettled(c) {
    var R = roomOf(c);
    if (!R || !R.ui || R.done || !links(R).some(function (L) { return L.connected; })) return;
    R.ui.st.textContent = ''; R.ui.st.classList.remove('err'); R.ui.st.hidden = true;
  }
  // Hauptverbindung (Einzelansicht: deren Zustand zeigt das Anruffenster) - die erste sichtbare
  // 2.5: die Verbindung, deren Kamera die Personenkachel zeigt (Begleitgeraet mit Kamera, Hauptgeraet ohne)
  function primary(R) {
    R = roomOf(R);
    if (MT && R.ui && !R.horn && links(R).length > 1) {
      var c = meetCalc(R), a = MT.arrange(c.tiles, c.lay, {}), t = c.tiles.filter(function (x) { return x.id === a.stage; })[0];
      var L = t && linkOf(R, t.dev); if (L) return L;
    }
    return shown(R)[0] || links(R)[0] || R;
  }
  // 2.5 (§4.2): eigene Geraete im Kopf statt als Kachel - Hauptgeraet: Chip "iPhone, Galaxy verbunden";
  // Begleitgeraet: "Begleitgeraet · Hauptgeraet MacBook"
  function ownChip(R, i) {
    var here = bridge() ? myDev().id : '', mine = (R.legs || []).filter(function (x) { return mineLeg(x) && x.device !== here; });
    if (R.companion) {
      var main = mine.filter(function (x) { return x.role !== 'companion'; })[0];
      i.appendChild(el('span', 'cl-chip', main && main.dev_name ? T('Begleitgerät · Hauptgerät {dev}', { dev: main.dev_name }) : T('Begleitgerät')));
      return;
    }
    if (!mine.length) return;
    var names = mine.map(function (x) { return x.dev_name || T('Gerät'); }).join(', ');
    var ch = el('span', 'cl-chip cl-own', T('{devs} verbunden', { devs: names }));
    ch.title = T('Eigene Geräte im Anruf: {devs}', { devs: names });
    i.appendChild(ch);
  }
  // Personen im Anruf (eine Person kann mehrere Geraete haben, §4.1)
  function personCount(R) { var w = {}; (R.legs || []).forEach(function (x) { w[x.who || x.device] = true; }); return Math.max(1, Object.keys(w).length); }
  function drawInfo(c) {
    var R = roomOf(c);
    if (!R.ui || R.done) return;
    if (R.horn) { hornInfo(R); return; }
    if (meshView(R)) { drawInfoMesh(R); return; }
    c = primary(R);
    var i = c.ui.info; i.textContent = '';
    ownChip(R, i);
    if (!c.ready && !c.connected) return;
    i.appendChild(lockEl(c.verified ? T('Ende-zu-Ende verschlüsselt') : T('verschlüsselt')));
    if (c.verified) i.lastChild.title = T('Medien mit DTLS-SRTP verschlüsselt; der Schlüssel-Fingerabdruck ist mit dem Chat-Schlüssel der Gegenseite signiert und geprüft.');
    if (c.connected) {
      i.appendChild(el('span', null, R.since ? durNow(R) : dur((Date.now() - c.t0) / 1000)));
      if (c.path) i.appendChild(el('span', 'cl-path', c.path === 'relay' ? T('über Relais (TURN)') : T('direkt')));
      if (c.q) { var qq = el('span', 'cl-q cl-q-' + c.q, c.q === 'good' ? T('gute Verbindung') : c.q === 'mid' ? T('mittlere Verbindung') : T('schwache Verbindung')); i.appendChild(qq); }
      // stumm beim Gegenueber: auch bei laufendem Video sichtbar (der Name mit 🔇 ist dann ausgeblendet)
      if (c.remoteState.mic === false) i.appendChild(el('span', 'cl-snd cl-peer-muted', '🔇 ' + T('{name} ist stummgeschaltet', { name: c.peer.name || c.peer.username || '' })));
      else if (c.snd === 'ok') i.appendChild(el('span', 'cl-snd', T('Ton: empfangen')));
      else if (c.snd === 'none' || c.snd === 'blocked') {
        var sn = el('span', 'cl-snd cl-snd-no', c.snd === 'blocked' ? T('Ton: blockiert') : T('Ton: kein Ton'));
        sn.title = c.snd === 'blocked' ? T('Der Browser hat den Ton blockiert – tippen, um ihn einzuschalten') : T('Vom Gegenüber kommt kein Ton an.');
        i.appendChild(sn);
      }
    }
    if (c.ui.un) c.ui.un.hidden = !c.audioBlocked;
  }
  // Kachelansicht: Verschluesselung (alle Verbindungen geprueft), Dauer, Zahl der Teilnehmenden
  function drawInfoMesh(R) {
    var i = R.ui.info; i.textContent = '';
    ownChip(R, i);
    var ls = links(R), ver = ls.length && ls.every(function (L) { return L.verified; });
    i.appendChild(lockEl(ver ? T('Ende-zu-Ende verschlüsselt') : T('verschlüsselt')));
    if (ver) i.lastChild.title = T('Jede Verbindung ist mit DTLS-SRTP verschlüsselt; die Fingerabdrücke sind mit den Chat-Schlüsseln der Geräte signiert und geprüft.');
    if (R.since) i.appendChild(el('span', null, durNow(R)));
    var np = personCount(R), nd = Math.max((R.legs || []).length, ls.length + 1), lim = R.limit || 0;
    // 2.5 (§4.1): wie im Knoten-Pfad - Chip mit Personen (Symbol + Zahl), Geraetegrenze erst ab Grenze - 2 ("11/12");
    // im 1:1 kein Zaehler (S2)
    if (R.kind === 'group' && !R.dm) {
      var near = lim && nd >= lim - (lim > 6 ? 2 : 0), cnt = el('span', 'cl-count cl-chip');   // kleine Mesh-Grenze: erst wenn voll
      cnt.appendChild(icon('users')); cnt.appendChild(document.createTextNode(near ? nd + '/' + lim : String(np)));
      cnt.title = near ? T('{n}/{m} Geräte', { n: nd, m: lim }) : T('{n} {n:Person|Personen}', { n: np }) + ' · ' + T('{n} Geräte', { n: nd });
      cnt.setAttribute('aria-label', cnt.title); i.appendChild(cnt);
    }
    var blocked = ls.some(function (L) { return L.audioBlocked; });
    if (R.ui.un) R.ui.un.hidden = !blocked;
  }
  function drawMedia(c) {
    var R = roomOf(c);
    if (!R.ui || R.done) return;
    // 2.5: das eigene Bild zeigt nur die Kamera - der eigene Bildschirm wird nie gespiegelt (§1.5); abschaltbar (Layout-Menue)
    var mine0 = R.cam && R.cam.readyState !== 'ended' ? R.cam : null;
    if (mine0) { if (!R.ui.lv.srcObject || R.ui.lv.srcObject.getTracks()[0] !== mine0) { R.ui.sv.classList.remove('live'); R.ui.lv.srcObject = new MediaStream([mine0]); } }
    else { R.ui.lv.srcObject = null; R.ui.sv.classList.remove('live'); }
    // Design-Runde 09: im Videoanruf (oder nachdem die Kamera einmal an war) bleibt das eigene Bild mit Platzhalter stehen
    if (mine0) R.camSeen = true;
    var selfWant = !!mine0 || R.media === 'video' || !!R.camSeen, selfShow = mtPref('saga-call-selfshow', '1') !== '0';
    R.ui.sv.hidden = !selfWant || !selfShow;
    R.ui.slb.textContent = mine0 ? T('Du') : T('Du') + ' · ' + T('Kamera aus');
    R.ui.w.classList.toggle('self-off', selfWant && !selfShow);
    R.ui.w.classList.toggle('screen', !!R.screen);
    if (!R.horn && MT && !!R.meshOn !== meshView(R)) { drawTiles(R); return; }
    if (c.tile) { drawTile(c); drawShare(R); playAudio(c); return; }
    if (R.horn) { hornDraw(R); return; }
    if (meshView(R)) { meetSoon(R); drawShare(R); pipBtn(R, false); return; }
    var bigT = c.ui.rv.srcObject && c.ui.rv.srcObject.getVideoTracks()[0];
    var rvid = !!(bigT && bigT.readyState === 'live' && !bigT.muted);
    var show = rvid && (c.gotState ? c.remoteState.cam || c.remoteState.screen : true);
    var smT = c.ui.rv2.srcObject && c.ui.rv2.srcObject.getVideoTracks()[0];
    var small = !!(show && smT && smT.readyState === 'live' && !smT.muted);
    c.ui.w.classList.toggle('has-small', small);
    c.ui.w.classList.toggle('peer-screen', !!(show && c.remoteState.screen));
    if (small && c.ui.rv2.paused) c.ui.rv2.play().catch(function () {});
    c.ui.w.classList.toggle('has-video', show);
    c.ui.w.classList.toggle('peer-muted', c.remoteState.mic === false);
    if (show && c.ui.rv.srcObject && c.ui.rv.paused) c.ui.rv.play().catch(function () {});
    pipBtn(c, show);
    pipDraw(c);
    drawShare(c);
    playAudio(c);
    selfFit(R); idleCheck(R);
  }
  // Leiste beim Teilen: nur noch die eigene (rot, 32 px, oben links, mit "Beenden", blendet nie aus). Wer anderes teilt,
  // steht als Hinweis-Chip unten links in der Buehne (2.5, meetDraw) - kein Banner oben mittig mehr (verdeckte Inhalt).
  function drawShare(c) {
    var R = roomOf(c);
    var b = R.ui && R.ui.share; if (!b || R.done) return;
    if (R.horn) return;                                // 2.5: hornShare (aus hornDraw)
    c = R;
    var mesh = !MT && meshView(R);
    b.textContent = '';
    b.classList.toggle('me', !!c.screen);
    if (c.screen) {
      b.appendChild(el('span', 'cl-share-dot'));
      b.appendChild(el('span', 'cl-share-t', c.mix ? T('Du teilst deinen Bildschirm und den Ton') : T('Du teilst deinen Bildschirm')));
      if (c.camPaused) b.appendChild(el('span', 'cl-share-s', T('Kamera pausiert (langsame Verbindung)')));
      b.appendChild(btn(T('Teilen beenden'), 'cl-pill cl-share-stop', function () { if (live(c) && c.screen) stopScreen(c); }, T('Teilen beenden')));
      b.hidden = false;
    } else if (!MT && mesh) {                          // ohne Meeting-Logik (Datei fehlt): wie 2.4
      var sh = links(R).filter(function (L) { return L.remoteState.screen && L.connected; })[0];
      if (sh) { b.appendChild(el('span', 'cl-share-t', T('{name} teilt den Bildschirm', { name: (sh.peer && (sh.peer.name || sh.peer.username)) || '' }))); b.hidden = false; }
      else b.hidden = true;
    } else b.hidden = true;
  }
  function drawCtl(c) {
    c = roomOf(c);
    if (!c.ui || c.done) return;
    var x = c.ui.ctl; x.textContent = '';
    // 2.5: Kuerzel im Tooltip ("Mikrofon (M)"), der Vorlesetext bleibt ohne (Tests und Screenreader)
    var kb = function (b, k) { if (!mobile) b.title = b.getAttribute('aria-label') + ' (' + k + ')'; return b; };
    var on = micOn(c), stuck = micHint(c);            // 2198: haengt die Aufnahme, zeigt der Knopf "aus" und gibt beim Klick frei
    micWatch(c);
    var m = kb(btn(icon(on ? 'mic' : 'micOff'), 'cl-round' + (on ? '' : ' off'), function () { toggleMic(c); },
      stuck ? T('Mikrofon antippen, um es freizugeben') : on ? T('Stummschalten') : T('Mikrofon einschalten')), 'M');
    m.setAttribute('aria-pressed', String(!on)); x.appendChild(m);
    if (c.ui.mf && c.ui.mf.hidden === stuck) { c.ui.mf.hidden = !stuck; idleCheck(c); }
    var v = kb(btn(icon(c.cam ? 'cam' : 'camOff'), 'cl-round' + (c.cam ? '' : ' off'), function () { if (c.local) toggleCam(c); }, c.cam ? T('Kamera aus') : T('Kamera an')), 'V');
    v.setAttribute('aria-pressed', String(!c.cam)); x.appendChild(v);
    if (c.cam && mtPref('saga-call-selfshow', '1') === '0') v.classList.add('cl-camdot');   // Kamera sendet, eigenes Bild ausgeblendet
    if (navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia && !mobile) {
      var s = kb(btn(icon('screen'), 'cl-round' + (c.screen ? ' on' : ''), function () { if (links(c).length || c.horn) toggleScreen(c); }, c.screen ? T('Teilen beenden') : T('Bildschirm teilen')), 'S');
      s.setAttribute('aria-pressed', String(!!c.screen)); x.appendChild(s);
    }
    // 2.4: Wiedergabe an/aus (Begleitgeraet startet stumm) und "Hierher uebernehmen" fuer ein Begleitgeraet
    if (c.companion || !c.spkOut || meshView(c)) {
      var k = btn(icon(c.spkOut ? 'spk' : 'spkOff'), 'cl-round cl-spk' + (c.spkOut ? '' : ' off'), function () { if (c.spkOut) setSpk(c, false); else echoGuard(c, function () { setSpk(c, true); }); },
                  c.spkOut ? T('Ton aus') : T('Ton an'));
      k.setAttribute('aria-pressed', String(!c.spkOut)); k.classList.add('cl-sec'); x.appendChild(k);
    }
    if (c.companion && c.ready) { var tk = btn(T('Hierher übernehmen'), 'cl-pill cl-take cl-sec', function () { takeOver(c); }, T('Anruf auf dieses Gerät übernehmen')); x.appendChild(tk); }
    // 2.5 (MEETING-SPEC §2): Layout-Knopf rechts vom Lautsprecher, vor Auflegen - Menue Auto/Galerie/Sprecher/Praesentation
    if (layoutBtnOn(c)) {
      var lc = mtOf(c).force || layoutChoice();
      var lb = btn(icon('grid'), 'cl-round cl-layout', function () { layoutMenu(c); }, T('Layout') + ', ' + layoutName(lc));
      if (!mobile) lb.title = T('Layout') + ' (L)';
      lb.setAttribute('aria-haspopup', 'menu'); lb.setAttribute('aria-expanded', String(!!c.ui.w.querySelector('.cl-lmenu')));
      lb.classList.add('cl-sec'); x.appendChild(lb);
    }
    if (!c.horn && meshView(c) && MT) {              // 2.5 (§9): Teilnehmerliste auch im Mesh
      var mb2 = btn(icon('users'), 'cl-round cl-people' + (c.plist ? ' on' : ''), function () { c.plist = !c.plist; meetList(c); drawCtl(c); }, T('Teilnehmende'));
      mb2.setAttribute('aria-pressed', String(!!c.plist)); mb2.classList.add('cl-sec'); x.appendChild(mb2);
    } else if (c.plist && !c.horn) { c.plist = false; meetList(c); }
    if (c.horn && c.ready) {                           // 2.5: Teilnehmerliste
      var H = c.horn;
      var pb = btn(icon('users'), 'cl-round cl-people' + (H.plist ? ' on' : ''), function () {
        H.plist = !H.plist;
        if (H.plist && H.rpop) { H.rpop = false; hornRunePop(c); drawInfo(c); }   // nie zwei Fenster uebereinander (Nr. 071)
        hornList(c); drawCtl(c);
      }, T('Teilnehmende'));
      pb.setAttribute('aria-pressed', String(!!H.plist)); pb.classList.add('cl-sec'); x.appendChild(pb);
    }
    // 2.5 (L9): direkter 1:1 (kein Raum) kann nicht in eine Gruppe umziehen - der Knopf sagt warum (Text vom Server)
    if (c.kind !== 'group' && !c.horn && c.connected && !c.companion && feat('call_move')) {
      x.appendChild(btn(icon('userPlus'), 'cl-round cl-add-dm cl-sec', function () {
        HK.toast((c.call && c.call.move_hint) || T('Dieser Anruf läuft direkt zwischen euren Geräten – jemanden dazuholen geht nur über einen Anruf-Knoten. Legt dafür auf und startet einen Gruppenanruf in einer neuen Gruppe.'), null, null, 9000);
      }, T('Person hinzufügen')));
    }
    moreCtl(c, x);
    x.appendChild(btn(icon('phone'), 'cl-round cl-red', function () { hangup(c); }, T('Auflegen')));
    pipBtn(c, c.ui.w.classList.contains('has-video'));
    pipDraw(c);
  }

  // 2.5 (Design-Check): schmale Fenster (< 600 px) - passen Haupt- und Nebenknoepfe nicht in eine Zeile (mehr als fuenf
  // Knoepfe), wandern die Nebenknoepfe (Ton, Uebernehmen, Layout, Teilnehmende) in ein Menue "Mehr"; Auflegen bleibt immer
  // ganz sichtbar, die Leiste bricht nie um
  function ctlNarrow(c) { var w = c.ui.w; return !w.classList.contains('small') && (w.clientWidth || window.innerWidth) < 600; }
  function moreCtl(c, x) {
    var ui = c.ui, old = ui.w.querySelector('.cl-moremenu');
    if (old) old.remove();
    var sec = [].slice.call(x.querySelectorAll('.cl-sec')), n = x.children.length + 1;
    ui.ctl.classList.toggle('narrow', ctlNarrow(c));
    if (!ctlNarrow(c) || !sec.length || n <= 5) { ui.moreOpen = false; return; }
    var mb = btn(icon('more'), 'cl-round cl-more' + (ui.moreOpen ? ' on' : ''), function () { ui.moreOpen = !ui.moreOpen; drawCtl(c); if (!ui.moreOpen) idlePoke(c); }, T('Mehr'));
    mb.setAttribute('aria-haspopup', 'menu'); mb.setAttribute('aria-expanded', String(!!ui.moreOpen));
    x.appendChild(mb);
    if (!ui.moreOpen) { sec.forEach(function (b) { b.remove(); }); return; }
    var m = el('div', 'cl-moremenu'); m.setAttribute('role', 'menu'); m.setAttribute('aria-label', T('Mehr'));
    sec.forEach(function (b) {
      b.setAttribute('role', 'menuitem'); b.classList.add('cl-more-i');
      if (b.classList.contains('cl-round')) b.appendChild(el('span', 'cl-more-t', b.getAttribute('aria-label') || ''));
      m.appendChild(b);
    });
    // nach der Aktion schliessen (das Layout-Menue oeffnet sich danach ueber dem Knopf "Mehr")
    m.addEventListener('click', function () { setTimeout(function () { if (c.ui === ui && ui.moreOpen) { ui.moreOpen = false; drawCtl(c); } }, 0); });
    m.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); ui.moreOpen = false; drawCtl(c); var b = ui.ctl.querySelector('.cl-more'); if (b) b.focus(); } });
    ui.w.appendChild(m);
    setTimeout(function () {
      var off = function (e) { if (!m.parentNode) { document.removeEventListener('pointerdown', off, true); return; }
        if (!m.contains(e.target) && !mb.contains(e.target)) { document.removeEventListener('pointerdown', off, true); ui.moreOpen = false; drawCtl(c); } };
      document.addEventListener('pointerdown', off, true);
      var f = m.querySelector('.cl-more-i'); if (f) f.focus({ preventScroll: true });
    }, 0);
  }
  window.addEventListener('resize', function () {
    var R = C; if (!R || !R.ui || R.done) return;
    if (R.ui.ctl.classList.contains('narrow') !== ctlNarrow(R)) drawCtl(R);
    var Q = roomOf(R);   // Drehen: Seitenleiste <-> Blatt
    if (Q.plist && !Q.horn && Q.ui && Q.ui.w.classList.contains('plist-side') !== plistSide(Q.ui.w)) meetList(Q);
  });

  // --- 2.4: Bild-im-Bild -----------------------------------------------------------------------------------------------
  // Document-PiP (Chromium): eigenes kleines Fenster mit Fernbild, Stumm, Zurueck, Auflegen. Sonst Video-PiP des Fernbilds
  // (Chrome/Edge/Safari; Knoepfe ueber Media Session, wo es geht). Firefox: kein API -> Knopf ausgeblendet. Im PiP und bei
  // verstecktem Tab bittet der Client das Gegenueber per state.want um ein kleines Bild (spart Bandbreite und Akku).
  function pipKind() {
    if (window.documentPictureInPicture && typeof window.documentPictureInPicture.requestWindow === 'function') return 'doc';
    if (document.pictureInPictureEnabled && window.HTMLVideoElement && typeof HTMLVideoElement.prototype.requestPictureInPicture === 'function') return 'video';
    return '';
  }
  // Knopf nur, wo der Browser Bild-im-Bild kann (Video-PiP braucht ein Fernbild)
  function pipBtn(c, show) {
    c = roomOf(c);
    var pk = pipKind(), b = c.ui && c.ui.pipB; if (!b) return;
    b.hidden = !pk || (pk === 'video' && !show && !c.pip) || (meshView(c) && !c.horn);   // Mesh-Kacheln: kein Bild-im-Bild; Knoten: Sprecher
    b.classList.toggle('on', !!c.pip); b.setAttribute('aria-pressed', String(!!c.pip));
    b.title = c.pip ? T('Bild-im-Bild beenden') : T('Bild-im-Bild'); b.setAttribute('aria-label', b.title);
  }
  function pipSet(c, on) {
    on = !!on;
    if (c.pip === on) return;
    c.pip = on;
    if (c.ui && !c.done) drawMedia(c);
    stateOut(c);
  }
  function togglePip(c) { if (c.pip) pipClose(c); else pipOpen(c); }
  function pipOpen(c) {
    var k = pipKind();
    if (!k || !c.ui || c.done) return Promise.resolve(false);
    if (k === 'doc') return window.documentPictureInPicture.requestWindow({ width: 360, height: 270 }).then(function (w) { pipDoc(c, w); return true; },
      function () { return pipVideo(c); });
    return pipVideo(c);
  }
  function pipVideo(c) {
    var v = c.ui && c.ui.rv;
    if (!v || !v.srcObject || v.readyState < 1 || !v.requestPictureInPicture) return Promise.resolve(false);
    return v.requestPictureInPicture().then(function () { pipSet(c, true); return true; }, function () { return false; });
  }
  function pipDoc(c, w) {
    if (!live(c) || c.done) { w.close(); return; }
    c.pipWin = w;
    var d = w.document;
    [].forEach.call(document.querySelectorAll('link[rel="stylesheet"]'), function (l) {
      var n = d.createElement('link'); n.rel = 'stylesheet'; n.href = l.href; d.head.appendChild(n);
    });
    d.title = T('Anruf'); d.documentElement.className = document.documentElement.className;
    if (document.documentElement.dataset.theme) d.documentElement.dataset.theme = document.documentElement.dataset.theme;
    d.body.className = 'cl-pipdoc';
    var mk = function (tag, cls, txt) { var x = d.createElement(tag); if (cls) x.className = cls; if (txt) x.textContent = txt; return x; };
    var stage = mk('div', 'cl-pip-stage'), v = mk('video', 'cl-pip-v'), who = mk('div', 'cl-pip-who', (c.peer && (c.peer.name || c.peer.username)) || '');
    v.autoplay = true; v.muted = true; v.playsInline = true; v.setAttribute('playsinline', '');
    var ctl = mk('div', 'cl-pip-ctl');
    stage.appendChild(v); stage.appendChild(who); d.body.appendChild(stage); d.body.appendChild(ctl);
    c.pipUi = { d: d, v: v, stage: stage, ctl: ctl };
    w.addEventListener('pagehide', function () { if (c.pipWin === w) { c.pipWin = null; c.pipUi = null; pipSet(c, false); } });
    pipSet(c, true);
    pipDraw(c);
  }
  function pipDraw(c) {
    var u = c.pipUi; if (!u || !c.ui) return;
    var src = c.ui.rv.srcObject, vid = c.ui.w.classList.contains('has-video');
    if (u.v.srcObject !== src) { u.v.srcObject = src; if (src) u.v.play().catch(function () {}); }
    u.stage.classList.toggle('has-video', vid);
    u.ctl.textContent = '';
    var on = micOn(c);
    var m = btn(icon(on ? 'mic' : 'micOff'), 'cl-round' + (on ? '' : ' off'), function () { toggleMic(c); },
      micHint(c) ? T('Mikrofon antippen, um es freizugeben') : on ? T('Stummschalten') : T('Mikrofon einschalten'));
    m.setAttribute('aria-pressed', String(!on));
    u.ctl.appendChild(u.d.adoptNode(m));
    u.ctl.appendChild(u.d.adoptNode(btn(icon('back'), 'cl-round', function () { pipClose(c); try { window.focus(); } catch (e) { /* egal */ } }, T('Zurück zum Anruffenster'))));
    u.ctl.appendChild(u.d.adoptNode(btn(icon('phone'), 'cl-round cl-red', function () { hangup(c); }, T('Auflegen'))));
  }
  function pipClose(c) {
    var w = c.pipWin;
    c.pipWin = null; c.pipUi = null;
    if (w) { try { w.close(); } catch (e) { /* schon zu */ } }
    if (c.ui && document.pictureInPictureElement && document.pictureInPictureElement === c.ui.rv && document.exitPictureInPicture) {
      document.exitPictureInPicture().catch(function () {});
    }
    pipSet(c, false);
  }
  // Media Session: Stumm/Auflegen in der Video-PiP-Ansicht, automatisches Bild-im-Bild beim Tab-Wechsel (Chrome)
  function mediaSession(c) {
    var ms = navigator.mediaSession; if (!ms || !ms.setActionHandler) return;
    var set = function (a, fn) { try { ms.setActionHandler(a, fn); } catch (e) { /* Browser kennt die Aktion nicht */ } };
    set('togglemicrophone', c ? function () { if (live(c)) toggleMic(c); } : null);
    set('hangup', c ? function () { if (live(c)) hangup(c); } : null);
    set('enterpictureinpicture', c ? function () { if (live(c) && !c.pip) pipOpen(c); } : null);
    if (c && c.mic) msMic(true);                     // 2198: nie false ohne Geste (WebKit schaltet sonst die Aufnahme stumm)
  }

  // --- 2.5 Gjallarhorn (P3 Web-Minimum, P5 voller Web-Client): Gruppenanruf ueber Knoten ------------------------------
  // Der Server liefert Kandidaten (horn.candidates: Knoten mit je eigenen, 60 s gueltigen Medien-Token). Das Geraet misst
  // beim Beitritt alle parallel (TLS-Aufbau + 5 WSS-Pings ueber /probe, mit udp_ok dazu ein STUN-Binding; zusammen
  // hoechstens 800 ms), waehlt nach Punktzahl (static/horn.js, Konzept §2.6) und baut zum Knoten eine Ton- und eine
  // Bild-Leitung auf (H1; ICE-TCP, ohne Verbindung nach 4 s TURN-TLS) bzw. auf dem UDP-Weg eine Leitung mit BUNDLE. An jedem
  // Sender und Empfaenger haengt der Frame-E2E-Worker (static/frame-e2e.js, saga-horn/v1); den eigenen Frame-Schluessel
  // verteilt es als fkey ueber den versiegelten Signalweg (nie ueber den Knoten). Der Knoten sieht nur verschluesselte
  // Rahmen. Wer welche Plaetze belegt und welche CSRC jedes Geraet hat, schiebt der Knoten ueber den Ereigniskanal je Bein
  // (/api/sfu/leg/{id}/events) - beim Beitritt sofort, also vor dem ersten Rahmen. Peer-Kennung -> Geraet: Teilnehmerliste
  // (hpn je Knoten).
  // Live-Umschalten (make-before-break, Hysterese in static/horn.js): Verbindung weg (ICE disconnected > 2 s, Bein
  // beendet) bzw. Knoten leert sich -> sofort auf den naechsten Kandidaten; anderer Knoten deutlich besser -> nach den Regeln
  // in §2.6. Das neue Bein steht und sendet, bevor das alte schliesst; die Frame-Schluessel bleiben gleich (E2E haengt nicht
  // am Knoten). Ton: solange das neue Bein nichts liefert, spielt das alte (keine Luecke); Bild: ein Schluesselbild.
  // Kachelansicht bis 25 mit Last-N (Desktop 9 bewegt, Handy 4; die uebrigen als Standbild mit Sprechring),
  // Sprecheransicht, Bildschirm ueber den Knoten, Weg UDP/TCP/TLS mit Qualitaetspunkt, Runensiegel, Teilnehmerliste mit
  // Stummschalten und Entfernen (Gastgeber).
  // Last-N (H6): Desktop 9 bewegte Bilder, Handy 4 - der Sprecherplatz zaehlt mit (Kachelplaetze = Last-N - 1)
  var HORN_WAIT_TCP = 4000, HORN_WAIT_UDP = 2000, HORN_WAIT_TURN = 10000, HORN_TILES = (mobile ? 4 : 9) - 1, HORN_MON = 500, HORN_PING = 2000;
  var HORN_CANDS_EVERY = 30000, HORN_BAD_MS = 60000;
  function hornCan() { return typeof RTCRtpScriptTransform === 'function' || !!(window.RTCRtpSender && RTCRtpSender.prototype.createEncodedStreams); }
  var HORN_V = (function () {
    var s = (document.currentScript && document.currentScript.src) || '', m = /[?&]v=([^&#]+)/.exec(s);
    return m ? '?v=' + m[1] : '';
  })();
  var HORN_SRC = '/static/frame-e2e.js' + HORN_V, HORN_LOGIC = '/static/horn.js' + HORN_V, HORN_FRAMES = '/static/horn-frames.js' + HORN_V;
  var hornLibP = null;
  function hornScript(src, ready) {
    if (ready()) return Promise.resolve();
    return new Promise(function (ok, bad) {
      var s = document.createElement('script'); s.src = src;
      s.onload = function () { if (ready()) ok(); else bad(new Error('horn')); };
      s.onerror = function () { bad(new Error(T('Verschlüsselung für große Anrufe nicht ladbar.'))); };
      document.head.appendChild(s);
    });
  }
  function hornLib() {
    if (!hornLibP) hornLibP = Promise.all([hornScript(HORN_SRC, function () { return !!window.SagaFrameE2E; }),
                                           hornScript(HORN_LOGIC, function () { return !!window.SagaHorn; })])
      .then(function () { return window.SagaFrameE2E; }, function (e) { hornLibP = null; throw e; });
    return hornLibP;
  }
  // 2.5: Ansicht aus der Layout-Wahl (saga-call-layout, uebernimmt saga-horn-view): Galerie = Kacheln, Sprecher = Sprecheransicht
  function hornView() { var v = layoutChoice(); return v === 'speaker' || v === 'presentation' ? 'speaker' : 'grid'; }
  function hornNew(R, blk) {
    R.horn = { blk: blk || {}, vown: {}, rseq: 0, X: null, L: null, key: null, q: [], peers: {}, known: {}, acks: {}, ackT: null, rekeyT: null, started: false,
               cur: null, next: null, olds: [], seq: 0, bad: {}, sw: null, meas: {}, switches: [], switching: false, rcT: null, rc: null, rcKeep: null,
               tiles: {}, more: null, view: R.dm ? 'speaker' : hornView(), st: {}, stT: null, monT: null, spkT: null, candT: 0, statT: 0, q5: null, net: null,
               runes: null, runesKey: '', plist: false, rpop: false, spk: null, speaking: {}, rosterT: 0, note: '', sent: 0 };
    return R.horn;
  }
  // 2.5 P6 (Robustheit): jede Anfrage an den Knoten mit Zeitlimit - ein Bein haengt nie stumm in "new"; Medien-Token
  // gelten 60 s - aeltere als 30 s vor dem Verbinden frisch holen (hornTry), nach 401 einmal neu (hornLeg)
  var HORN_FETCH_MS = 15000, HORN_FRESH_MS = 30000;
  function hornFetch(url, body, method) {
    var ac = window.AbortController ? new AbortController() : null, tm = ac ? setTimeout(function () { ac.abort(); }, HORN_FETCH_MS) : 0;
    return fetch(url, { method: method || (body ? 'POST' : 'GET'), mode: 'cors', credentials: 'omit', cache: 'no-store', signal: ac ? ac.signal : undefined,
                        headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) {
        clearTimeout(tm);
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) { var e = new Error(j.error || ('HTTP ' + r.status)); e.status = r.status; throw e; }
          return j;
        });
      }, function (e) {
        clearTimeout(tm);
        throw new Error(T('Verbindung nicht aufgebaut: {err}', { err: e && e.name === 'AbortError' ? 'timeout' : ((e && e.message) || '?') }));
      });
  }
  // Gegenueber eines anderen Geraets fuer Versiegeln/Oeffnen (Schluessel je Person, im Raum zwischengespeichert)
  function hornPeer(R, x) {
    var H = R.horn, P = H.peers[x.device];
    if (!P) P = H.peers[x.device] = { id: R.id, v2: R.v2, room: R, peer: personOf(x), peerDevs: {}, sent: {} };
    return P;
  }
  // Ein POST /signal an mehrere Geraete: {geraet: body}
  // 2437: bei 429 (Ratenbegrenzung) fkey/state nach retry_after erneut (SagaHorn.rateDelay u. a.), hoechstens 3 mal
  function hornSend(R, bodies, rateTry, rateSince) {
    var devs = Object.keys(bodies), H = R.horn, L = window.SagaHorn, since = rateSince || 0;
    rateTry = rateTry || 0;
    if (!devs.length || !R.id || R.ending) return Promise.resolve();
    return Promise.all(devs.map(function (d) {
      var x = legOf(R, d); if (!x) return null;
      var P = hornPeer(R, x);
      return peerKeys(P).then(function () { return P.peerDevs[d] ? null : peerKeys(P, true); }).then(function () {
        return P.peerDevs[d] ? [d, seal(P, d, bodies[d])] : null;      // Geister-Geraet (nicht signiert): bekommt nichts
      }).catch(function () { return null; });
    })).then(function (list) {
      var sig = {}; list.forEach(function (x) { if (x) sig[x[0]] = x[1]; });
      if (!Object.keys(sig).length || !live(R)) return;
      var sent = {}; Object.keys(sig).forEach(function (d) { sent[d] = bodies[d]; });
      // frische Sendung ersetzt wartende aeltere derselben Art (Marke: spaete 429 stellt nichts Neueres zurueck)
      if (L && H && !rateTry) since = (H.rateQ || (H.rateQ = new L.RateQueue())).supersede(sent);
      return api('POST', '/api/calls/' + R.id + '/signal', { device: myDev().id, signals: sig }).then(function (r) {
        // 2.5 (Uebergabe): Ziele, die kein Endpunkt mehr sind, verwirft der Server einzeln (dropped) - Liste ist veraltet
        if (r && Array.isArray(r.dropped) && r.dropped.length && H && Date.now() - (H.rosterT || 0) > 2000) {
          H.rosterT = Date.now();
          api('GET', '/api/calls/' + R.id + '?device=' + q(myDev().id)).then(function (k) { if (live(R) && k.call) rosterIn(R, k.call.legs, k.call); }).catch(function () {});
        }
      }, function (e) {
        if (e.status === 409) remoteEnded(R, { reason: 'gone' });
        else if (L && L.mfaBlocked && L.mfaBlocked(e)) { if (H && H.rateQ) H.rateQ.halt(); }      // 2777: nie wiederholen
        else if (e.status === 429 && L && H) {
          rateRetry(L, H.rateQ || (H.rateQ = new L.RateQueue()), sent, e, rateTry, since, function () { return live(R) && !R.ending && R.horn === H; },
                    function () { return (R.legs || []).map(function (x) { return x.device; }); }, myDev().id,
                    function (b) { return hornSend(R, b, rateTry + 1, since); });
        }
      });
    }).then(function () { if (H && !rateTry) H.sent = (H.sent || 0) + devs.length; });
  }
  // 2437: nur fkey/state, nach Wartezeit, ohne Ersetztes/Beendetes/Gegangenes; send(bodies) sendet erneut (Versuch + 1)
  // 2777: 403 mfa_setup_required (Server-Schalter mfa_strict) nie wiederholen - L.rateStep liefert dann null, die
  // Warteschlange haelt an (Q.halt) und bleibt still, auch fuer schon wartende Bodies (HK.mfaBlocked, static/common.js)
  function rateRetry(L, Q, sent, e, tried, since, active, legs, here, send) {
    if (L.mfaBlocked && L.mfaBlocked(e)) { Q.halt(); return; }
    var x = L.resendable(sent); if (!Object.keys(x).length) return;
    var ms = L.rateStep ? L.rateStep(e, tried, Math.random()) : L.rateDelay(L.rateRetryAfter(e), tried, Math.random()); if (ms == null) return;
    var tok = Q.park(x, since);
    setTimeout(function () {
      if (HK.mfaBlocked) { Q.halt(); return; }
      var b = Q.due(tok, legs(), here, active());
      if (Object.keys(b).length) send(b);
    }, ms);
  }
  function hornFkey(H, k) { return window.SagaFrameE2E.fkeyBody({ n: k.n, key: k.key, s: k.s }); }
  // Schluesselplan nach der Teilnehmerliste: Neue bekommen den (geratschten) neuesten Schluessel, nach einem Abgang ein
  // neuer Zufallsschluessel an alle Verbliebenen (Umschalten nach 1,5 s im Worker; Abgaenge binnen 0,5 s gebuendelt)
  function hornKeys(R) {
    var H = R.horn; if (!H || !H.key || !live(R)) return;
    var me_ = myDev().id, now = {}, add = [], gone = [];
    (R.legs || []).forEach(function (x) { if (x.device !== me_) now[x.device] = true; });
    Object.keys(now).forEach(function (d) { if (!H.known[d]) add.push(d); });
    Object.keys(H.known).forEach(function (d) { if (!now[d]) gone.push(d); });
    gone.forEach(function (d) { delete H.known[d]; delete H.st[d]; H.X.gone(d); });
    if (gone.length) {
      clearTimeout(H.rekeyT);
      H.rekeyT = setTimeout(function () {
        if (!live(R)) return;
        H.X.own('rekey').then(function (k) {
          H.key = k; var b = {}; Object.keys(H.known).forEach(function (d) { b[d] = hornFkey(H, k); });
          return hornSend(R, b);
        });
      }, 500);
    }
    if (!add.length) return;
    add.forEach(function (d) { H.known[d] = true; });
    var go = H.started ? H.X.own('ratchet') : Promise.resolve(H.key);   // erste Runde: Startschluessel an alle
    H.started = true;
    go.then(function (k) {
      H.key = k; var b = {};
      add.forEach(function (d) { b[d] = hornFkey(H, k); });
      return hornSend(R, b);
    }).then(function () { hornStateOut(R, add); });
  }
  // Signale, die noch nicht ausgewertet werden koennen (Bibliothek H.X laedt noch, Absender nicht in der Liste): hoechstens
  // HORN_Q, die aeltesten fallen heraus (2.6, Bugs-DB 2429: vorher wuchs die Warteschlange bis H.X unbegrenzt)
  var HORN_Q = 200;
  function hornQ(H, d) { H.q.push(d); if (H.q.length > HORN_Q) H.q.shift(); }
  // Signale im Knoten-Anruf: fkey (Schluessel eines Senders), fkey-ack (ok:false = Nachforderung), state (Mikrofon,
  // Kamera, Bildschirm - fuer Kacheln und Teilnehmerliste)
  function hornSig(R, d) {
    var H = R.horn;
    if (!H.X) { hornQ(H, d); return; }
    var x = legOf(R, d.from_device);
    if (!x) { hornQ(H, d); return; }
    openSig(hornPeer(R, x), d).then(function (b) {
      if (!b || !live(R)) return;
      // 2.6 (Bugs-DB 2263): nur bekannte Typen (SagaHorn.sigKind) - reservierte dtmf/svc-join und alles Unbekannte still
      // verwerfen, auch wenn Zusatzfelder wie fkey oder state aussehen
      var kind = H.L.sigKind(b, 'horn');
      if (kind === 'unknown') return;
      var F = window.SagaFrameE2E;
      // Horn-Fix: Mesh-Signal (Angebot/ICE/Antwort) eines Geraets, das schon auf direkt gewechselt hat - call.topo kam hier
      // noch nicht an: jetzt wechseln und das Signal ueber den Mesh-Weg zustellen
      // Nur nach Bestaetigung durch den Server (topo mesh) - sonst koennte ein Teilnehmer per Signal den Wechsel ohne
      // POST /direct erzwingen. Signale bis dahin sammeln (hornToMesh stellt sie zu, auch wenn call.topo zuerst kommt).
      if ((kind === 'offer' || kind === 'answer' || kind === 'ice') && feat('horn_direct1')) {
        (H.meshQ = H.meshQ || []).push(d); if (H.meshQ.length > 80) H.meshQ.shift();
        if (H.meshChk) return;
        H.meshChk = true;
        api('GET', '/api/calls/' + R.id).then(function (r) {
          H.meshChk = false;
          if (!live(R) || R.horn !== H) return;
          if (r && r.call && r.call.topo === 'mesh') { if (Array.isArray(r.call.legs)) R.legs = r.call.legs; hornToMesh(R, null); } else H.meshQ = [];
        }, function () { H.meshChk = false; H.meshQ = []; });
        return;
      }
      if (kind === 'fkey') {
        var k = F.parseFkey(b); if (!k) return;
        H.X.peer(d.from_device, k.n, k.key, k.s).then(function (okk) { if (okk) hornAck(R, d.from_device, k.n, k.s, true); });
      } else if (kind === 'fkey-ack') {
        var a = F.parseFkeyAck(b);
        if (a && !a.ok) hornResend(R, d.from_device);   // 2441: gesammelt, je Empfaenger gedrosselt
      } else if (kind === 'state') {
        // "Hierher uebernehmen" im Knoten-Anruf: das neue eigene Geraet meldet ready + replaces = dieses Geraet
        if (b.ready && b.replaces === myDev().id && x.me) { handoverOut(R, d.from_device); return; }
        H.st[d.from_device] = { mic: b.mic !== false, cam: !!b.cam, screen: !!b.screen };
        if (Array.isArray(b.hp)) {                     // P9/P10: Kennungen des Absenders an seinen Knoten
          if (!H.hpx) H.hpx = {};
          H.hpx[d.from_device] = b.hp.filter(function (x) { return typeof x === 'string' && x.length <= 64; }).slice(0, 4);
          hornMap(R);
        }
        hornDraw(R); hornList(R);
      }
    });
  }
  // 2441: Nachforderung (fkey-ack ok:false) beantworten - SagaHorn.ResendQueue sammelt die Anfragenden kurz und gedrosselt,
  // dann geht der NEUESTE eigene Schluessel an alle in einer Anfrage (nie ein aelterer, docs/HORN-E2E.md §4)
  function hornResend(R, dev) {
    var H = R.horn; if (!H || !H.L || !H.L.ResendQueue) return;
    var Q = H.resendQ || (H.resendQ = new H.L.ResendQueue()), ms = Q.add(dev, Date.now(), Math.random);
    if (!ms) return;
    setTimeout(function () {
      if (!live(R) || R.horn !== H) return;
      var devs = Q.take(Date.now()).filter(function (x) { return !!legOf(R, x); });
      if (!devs.length) return;
      H.X.ownKeys().then(function (ks) {
        if (!ks[0] || !live(R) || R.horn !== H) return;
        var o = {}; devs.forEach(function (x) { o[x] = hornFkey(H, ks[0]); }); hornSend(R, o);
      });
    }, ms);
  }
  function hornAck(R, to, n, s, okk) {
    var H = R.horn; if (!H) return;
    H.acks[to] = window.SagaFrameE2E.fkeyAckBody(n, s, okk);
    if (!H.ackT) H.ackT = setTimeout(function () { H.ackT = null; var b = H.acks; H.acks = {}; hornSend(R, b); }, 100);   // gebuendelt
  }
  // Eigener Zustand an alle (bzw. nur an neue Geraete) - gebuendelt
  function hornStateOut(R, only) {
    var H = R.horn; if (!H || !H.X || !live(R)) return;
    var send = function (devs) {
      var body = JSON.stringify({ t: 'state', mic: micOn(R) && !R.companion, cam: !!(R.cam && R.cam.readyState === 'live'), screen: !!R.screen,
                                  hp: hornMyRefs(R) }), b = {};
      devs.forEach(function (d) { if (H.known[d]) b[d] = body; });
      return hornSend(R, b);
    };
    if (only) { send(only); return; }
    clearTimeout(H.stT);
    H.stT = setTimeout(function () { H.stT = null; if (live(R)) send(Object.keys(H.known)); }, 300);
  }
  function hornDevName(R, dev) { var x = legOf(R, dev); return x ? (x.name || '?') : '?'; }
  function hornNote(R, s) { var H = R.horn; if (H) H.note = s || ''; if (s) status(R, s); }

  // --- Messung (§2.6): TLS-Aufbau + 5 WSS-Pings, dazu UDP (STUN-Binding) bei udp_ok; alles parallel, <= 800 ms ----------
  function hornProbe(c, ms) {
    var t0 = performance.now(), out = { ok: false, tls: null, rtts: [], udp: null };
    var wss = new Promise(function (done) {
      var ws, sent = {}, n = 0, fin = function () { try { ws.close(); } catch (e) { /* zu */ } done(); };
      try { ws = new WebSocket(c.url.replace(/^http/, 'ws') + '/probe'); } catch (e) { done(); return; }
      var ping = function () { n++; sent[n] = performance.now(); ws.send('p' + n); };
      ws.onopen = function () { out.tls = Math.round(performance.now() - t0); ping(); };
      ws.onmessage = function (e) {
        var k = +String(e.data).slice(1); if (!sent[k]) return;
        out.rtts.push(Math.round((performance.now() - sent[k]) * 10) / 10); out.ok = true;
        if (out.rtts.length >= window.SagaHorn.K.PINGS) fin(); else ping();
      };
      ws.onerror = fin; ws.onclose = function () { done(); };
      setTimeout(fin, ms);
    });
    var udp = !c.udp ? Promise.resolve() : new Promise(function (done) {
      var pc, u = new URL(c.url), t1 = performance.now(), fin = function () { try { pc.close(); } catch (e) { /* zu */ } done(); };
      try { pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:' + u.hostname + ':' + (u.port || 443) }] }); } catch (e) { done(); return; }
      // Antwort des Knotens auf das STUN-Binding: srflx-Kandidat; ohne NAT verwirft der Browser den (gleich der eigenen
      // Adresse) - dann zaehlt das Ende der Kandidatensuche ohne Fehler fuer diesen Server
      var err = false;
      out.ulog = [];
      pc.onicecandidate = function (e) {
        out.ulog.push(e.candidate ? (/ typ (\w+)/.exec(e.candidate.candidate) || [])[1] || '?' : 'ende');
        if (e.candidate && / typ srflx /.test(e.candidate.candidate)) { out.udp = Math.round(performance.now() - t1); fin(); }
      };
      pc.onicecandidateerror = function (e) { err = true; out.ulog.push('fehler ' + (e && e.errorCode)); };
      // nach der Frist: nur eigene Kandidaten, keine Antwort und kein Fehler = unklar (ohne NAT verwirft der Browser den
      // srflx-Kandidaten, die Suche auf anderen Schnittstellen laeuft noch) - dann probiert hornOpen UDP kurz aus
      setTimeout(function () { if (out.udp == null && !err && out.ulog.indexOf('host') >= 0) out.udpMaybe = true; }, ms - 5);
      pc.onicegatheringstatechange = function () { if (pc.iceGatheringState === 'complete' && !err && out.udp == null) { out.udp = Math.round(performance.now() - t1); fin(); } };
      pc.createDataChannel('p');
      pc.createOffer().then(function (o) { t1 = performance.now(); return pc.setLocalDescription(o); }).catch(fin);
      setTimeout(fin, ms);
    });
    return Promise.all([wss, udp]).then(function () { return out; });
  }
  function hornMeasure(R, cands) {
    var H = R.horn, ms = window.SagaHorn.K.PROBE_MS, m = {};
    return Promise.all(cands.map(function (c) { return hornProbe(c, ms).then(function (r) { m[c.node] = r; H.meas[c.node] = r; }); }))
      .then(function () { return m; });
  }
  function hornBad(H, node) { return (H.bad[node] || 0) > Date.now(); }
  // Gemiedene Knoten: nach Fehlern 60 s, dazu der Knoten, den das Geraet gerade wegen Leeren/Abbruch verlaesst (Saga erfaehrt
  // das Leeren erst mit der naechsten Lastmeldung)
  function hornAvoid(H, extra) {
    var a = Object.keys(H.bad).filter(function (n) { return hornBad(H, n); });
    if (H.leaving && H.leaving.until > Date.now() && a.indexOf(H.leaving.node) < 0) a.push(H.leaving.node);
    (extra || []).forEach(function (n) { if (a.indexOf(n) < 0) a.push(n); });
    // Horn-Fix: den verlorenen Knoten nicht meiden - aber nur, bis er im Wiederaufbau selbst gescheitert ist (H.bad, Bugs-DB 2759);
    // sonst bietet der Server im foederierten 1:1 nie den Tunnel-Knoten an
    if (H.rcKeep && !hornBad(H, H.rcKeep)) a = a.filter(function (n) { return n !== H.rcKeep; });
    return a;
  }
  // --- Anruf-Diagnose (2.5, POST /api/calls/diag, Feature calldiag1; Vertrag docs/APP-API.md "Anruf-Diagnose") ---------
  // Proben aus den vorhandenen getStats-Laeufen (Knoten: hornStats alle 3 s, direkt: poll alle 2 s - je Quelle hoechstens
  // alle 5 s eine Probe): Empfang je Quelle (Bild), Senden je Simulcast-Schicht (rid) mit qualityLimitationReason und
  // encoderImplementation; Ereignisse: Schichtbelegung des Knotens (layout mit est_kbit), Wechsel, Weg, Empfangsqualitaet.
  // Alle 30 s und beim Auflegen (fetch keepalive) an den Server - nur wenn der Server calldiag1 meldet. Der Verlauf bleibt
  // zusaetzlich im Debug-Snapshot (HKCalls.horn().diag / HKCalls.room().diag).
  var DIAG = null, APPV = '';
  var DIAG_EVERY = 30000, DIAG_GAP = 15500, DIAG_SAMPLE = 5000, DIAG_BYTES = 30000;
  function diagOf(R) {
    R = roomOf(R); if (!R) return null;
    if (DIAG === null) {
      DIAG = false;
      api('GET', '/api/version').then(function (v) { DIAG = (v.features || []).indexOf('calldiag1') >= 0; APPV = String(v.version || '').replace(/[^A-Za-z0-9._+\-]/g, '').slice(0, 40); }).catch(function () {});
    }
    if (!R.dg) R.dg = { t0: Date.now(), s: [], e: [], hs: [], he: [], prev: {}, at: {}, last: Date.now(), sent: 0, st: 0, path: 'p2p', transport: '?', node: '' };
    return R.dg;
  }
  // 2.5: Kandidaten einer Verbindung je Typ zaehlen (h/s/p/r = host/srflx/prflx/relay; "6" = IPv6, "m" = mDNS-Name) - nur Zahlen
  function iceCount(c, k, cand) {
    var m = / typ (host|srflx|prflx|relay)/.exec(String(cand || '')), a = String(cand || '').split(' ')[4] || '';
    var key = (m ? m[1].charAt(0) : '?') + (/\.local$/i.test(a) ? 'm' : a.indexOf(':') >= 0 ? '6' : '');
    var o = c[k] = c[k] || {}; o[key] = (o[key] || 0) + 1;
  }
  function iceStr(o) { return Object.keys(o || {}).sort().map(function (k) { return k + o[k]; }).join(',') || '-'; }
  // Kurzbefund einer Mesh-Verbindung fuer die Diagnose (ohne Adressen): Geraet (6 Zeichen), Signal-/ICE-/DTLS-Zustand,
  // Antwort gesetzt, Kandidaten eigene (l) und erhaltene (r)
  function linkDiag(L) {
    var pc = L.pc;
    return String(L.peerDevice || '').slice(0, 6) + (L.peer && L.peer.me ? ' eigen' : '') + ' est' + (L.established ? 1 : 0) +
      ' con' + (L.connected ? 1 : 0) + (pc ? ' s=' + pc.signalingState + ' i=' + pc.iceConnectionState + ' d=' + pc.connectionState +
      ' g=' + pc.iceGatheringState + ' rd' + (pc.remoteDescription ? 1 : 0) : ' ohne-pc') +
      ' l=' + iceStr(L.iceOut) + ' r=' + iceStr(L.iceIn) + ' w' + (L.remoteIce || []).length + (L.net ? ' n=' + L.net : '');
  }
  function diagT(D) { return Math.max(0, Date.now() - D.t0); }
  function diagEv(R, k, d) {
    var D = diagOf(R); if (!D) return;
    var x = { t: diagT(D), k: k, d: String(d || '').replace(/[\x00-\x1f\x7f]/g, ' ').slice(0, 120) };
    D.e.push(x); if (D.e.length > 100) D.e.shift();
    D.he.push(x); if (D.he.length > 100) D.he.shift();
  }
  // Bugs-DB 2357: Wiedergabe eines Tonplatzes abgewiesen (play(), z. B. NotAllowedError = Autoplay) - je Stelle und Grund
  // hoechstens alle 10 s ein Ereignis "play"
  function diagPlay(R, where, e) {
    var D = diagOf(R); if (!D) return;
    var k = where + ':' + String((e && e.name) || 'Fehler').replace(/[^A-Za-z]/g, '').slice(0, 40), now = Date.now();
    D.pl = D.pl || {};
    if (now - (D.pl[k] || 0) < 10000) return;
    D.pl[k] = now;
    diagEv(R, 'play', k);
  }
  function diagMeta(R, path, transport, node) { var D = diagOf(R); if (D) { D.path = path; D.transport = transport || '?'; D.node = node || ''; } }
  function diagN(v) { return typeof v === 'number' && isFinite(v) && v >= 0 ? Math.round(v) : undefined; }
  // Ein Stats-Bericht -> Proben (nur Video, inbound und outbound); pre = Praefix der Quelle (Knoten 'v', direkt 'p' + Geraet)
  function diagRep(R, rep, pre) {
    var D = diagOf(R); if (!D || !rep) return;
    var now = Date.now(), rtt, srcOf = {};
    rep.forEach(function (x) { if (x.type === 'candidate-pair' && (x.nominated || x.selected) && x.state === 'succeeded' && typeof x.currentRoundTripTime === 'number') rtt = x.currentRoundTripTime * 1000; });
    rep.forEach(function (x) { if (x.type === 'media-source' && (x.kind === 'video' || x.kind === 'audio')) srcOf[x.id] = x; });
    rep.forEach(function (x) {
      if ((x.type === 'inbound-rtp' || x.type === 'outbound-rtp') && (x.kind || x.mediaType) === 'audio') { diagAud(D, x, pre, now, rtt, srcOf); return; }
      if ((x.type !== 'inbound-rtp' && x.type !== 'outbound-rtp') || (x.kind || x.mediaType) !== 'video') return;
      var out = x.type === 'outbound-rtp', key = pre + x.id;
      if (now - (D.at[key] || 0) < DIAG_SAMPLE - 300) return;
      var qd = x.qualityLimitationDurations || {}, src = out && x.mediaSourceId ? srcOf[x.mediaSourceId] : null;
      var cur = { ts: x.timestamp || now, b: (out ? x.bytesSent : x.bytesReceived) || 0, lost: x.packetsLost || 0, nack: x.nackCount || 0,
                  pli: x.pliCount || 0, fz: x.freezeCount || 0, kf: (out ? x.keyFramesEncoded : x.keyFramesDecoded) || 0,
                  // 2.5 (Labor 2.11.): Geraete-CPU sichtbar machen - Begrenzung des Kodierers, Kodier-/Dekodierzeit, verworfene Rahmen
                  qcpu: (qd.cpu || 0) * 1000, qbw: (qd.bandwidth || 0) * 1000, fr: (out ? x.framesEncoded : x.framesDecoded) || 0,
                  tt: ((out ? x.totalEncodeTime : x.totalDecodeTime) || 0) * 1000, drop: out ? (src && src.frames) || 0 : x.framesDropped || 0,
                  fzd: out ? 0 : (x.totalFreezesDuration || 0) * 1000 };
      var p = D.prev[key]; D.prev[key] = cur; D.at[key] = now;
      if (!p) return;                                  // erste Messung: nur Ausgangswerte
      var nfr = Math.max(0, cur.fr - p.fr);
      var dt = Math.max(1, cur.ts - p.ts) / 1000, d = function (k) { return Math.max(0, cur[k] - p[k]); };
      var sm = { t: diagT(D), dir: out ? 'out' : 'in', src: String(pre + (x.mid != null ? x.mid : '')).replace(/[^A-Za-z0-9_\-:.]/g, '').slice(0, 16),
                 rid: out && /^(l|m|h)$/.test(x.rid || '') ? x.rid : '', fps: diagN(x.framesPerSecond), h: diagN(x.frameHeight),
                 kbps: diagN(d('b') * 8 / 1000 / dt), nack: d('nack'), pli: d('pli'), kf: d('kf'), rtt: diagN(rtt) };
      if (!out) { sm.lost = d('lost'); sm.freeze = d('fz'); sm.fdrop = d('drop'); sm.fzms = Math.round(d('fzd')); }
      if (nfr) sm[out ? 'encms' : 'decms'] = Math.round(d('tt') / nfr * 10) / 10;
      if (out) {
        sm.qcpu = Math.round(d('qcpu')); sm.qbw = Math.round(d('qbw'));
        // Rahmen der Kamera, die der Kodierer nicht kodiert hat - nur fuer Schichten mit voller Bildrate (l hat bewusst 20 fps)
        if (src && sm.rid !== 'l') sm.fdrop = Math.max(0, d('drop') - nfr);
        sm.qlr = /^(none|cpu|bandwidth|other)$/.test(x.qualityLimitationReason || '') ? x.qualityLimitationReason : '';
        sm.enc = String(x.encoderImplementation || '').replace(/[^A-Za-z0-9 _()\[\].,:+\/\-]/g, '').slice(0, 60);
      }
      Object.keys(sm).forEach(function (k) { if (sm[k] === undefined || (!sm[k] && /^(qcpu|qbw|fdrop|fzms)$/.test(k))) delete sm[k]; });
      D.s.push(sm); if (D.s.length > 200) D.s.shift();
      D.hs.push(sm); if (D.hs.length > 300) D.hs.shift();
    });
    if (now - D.last >= DIAG_EVERY) diagFlush(R);
  }
  // Bugs-DB 2357: Ton-Probe (kind "a") je Spur, hoechstens alle 5 s - Empfang: Pakete, Verlust, Pegel (audioLevel x 100),
  // Zuwachs totalAudioEnergy (x 1000), abgespielte und verdeckte Samples (concealedSamples = nichts zum Abspielen da);
  // Senden: Rate und Pegel der Quelle (media-source). Leere Tonplaetze (nie ein Paket) erscheinen nicht.
  function diagAud(D, x, pre, now, rtt, srcOf) {
    var out = x.type === 'outbound-rtp', key = pre + 'a' + x.id;
    if (now - (D.at[key] || 0) < DIAG_SAMPLE - 300) return;
    var cur = { ts: x.timestamp || now, b: (out ? x.bytesSent : x.bytesReceived) || 0, pk: (out ? x.packetsSent : x.packetsReceived) || 0,
                lost: x.packetsLost || 0, en: x.totalAudioEnergy || 0, smp: x.totalSamplesReceived || 0, conc: x.concealedSamples || 0 };
    var p = D.prev[key]; D.prev[key] = cur; D.at[key] = now;
    if (!p || (!out && !cur.pk)) return;               // erste Messung bzw. Platz ohne Ton: nur Ausgangswerte
    var dt = Math.max(1, cur.ts - p.ts) / 1000, d = function (k) { return Math.max(0, cur[k] - p[k]); };
    var src = out && x.mediaSourceId ? srcOf[x.mediaSourceId] : null, lv = out ? src && src.audioLevel : x.audioLevel;
    var sm = { t: diagT(D), dir: out ? 'out' : 'in', kind: 'a', src: String(pre + (x.mid != null ? x.mid : '')).replace(/[^A-Za-z0-9_\-:.]/g, '').slice(0, 16),
               kbps: diagN(d('b') * 8 / 1000 / dt), pkts: d('pk'), rtt: diagN(rtt), alvl: typeof lv === 'number' ? diagN(lv * 100) : undefined };
    if (!out) { sm.lost = d('lost'); sm.aen = Math.round(d('en') * 1e5) / 100; sm.smp = d('smp'); sm.conc = d('conc'); }
    Object.keys(sm).forEach(function (k) { if (sm[k] === undefined) delete sm[k]; });
    D.s.push(sm); if (D.s.length > 200) D.s.shift();
    D.hs.push(sm); if (D.hs.length > 300) D.hs.shift();
  }
  // Senden: alle 30 s bzw. beim Auflegen. Der Server nimmt hoechstens 1 Meldung je 15 s an - beim Auflegen kurz danach
  // (Seite bleibt offen) wartet die letzte Meldung bis dahin; beim Schliessen der Seite geht sie sofort (keepalive).
  function diagFlush(R, final, unloading) {
    var D = R && R.dg; if (!D || !DIAG || !R.id || !/^[0-9a-f]{32}$/.test(R.id) || (!D.s.length && !D.e.length)) return;
    var now = Date.now();
    if (now - D.last < DIAG_GAP && D.sent) {
      if (final && !unloading) { clearTimeout(D.fT); D.fT = setTimeout(function () { diagFlush(R, true); }, DIAG_GAP - (now - D.last)); }
      return;
    }
    var b = { v: 1, call: R.id, plat: 'web', app: APPV, path: D.path, transport: D.transport, node: String(D.node || '').slice(0, 253), samples: D.s.slice(-200), events: D.e.slice(-100) };
    var body = JSON.stringify(b);
    while (body.length > DIAG_BYTES && b.samples.length) { b.samples = b.samples.slice(Math.ceil(b.samples.length / 4)); body = JSON.stringify(b); }
    D.s = []; D.e = []; D.last = now; D.sent++;
    try {
      fetch('/api/calls/diag', { method: 'POST', keepalive: true, credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: body })
        .then(function (r) {
          D.st = r.status;
          // 2.5 (Pruefer uebergabe-p2p): der Server zaehlt je Konto und Anruf - bei einer Uebernahme meldet das alte Geraet
          // (gleiches Konto) im selben Takt. Abgewiesene Meldung (z. B. mit ho-fail) nach der Sperrfrist wiederholen (hoechstens 2x)
          if (r.status === 429 && (D.retry || 0) < 2 && !unloading) {
            D.retry = (D.retry || 0) + 1; D.e = b.events.concat(D.e).slice(-100); D.s = b.samples.concat(D.s).slice(-200); D.last = Date.now();
            clearTimeout(D.fT); D.fT = setTimeout(function () { diagFlush(R, true); }, DIAG_GAP);
          } else if (r.ok) D.retry = 0;
        }).catch(function () { D.st = -1; });
    } catch (e) { /* Seite wird geschlossen */ }
  }
  function diagSnap(R) {
    var D = R && R.dg; if (!D) return null;
    return { on: !!DIAG, sent: D.sent, status: D.st, path: D.path, transport: D.transport, node: D.node, samples: D.hs.slice(), events: D.he.slice(), pending: D.s.length + D.e.length };
  }
  function hornLog(H, conn, what) {
    (H.log = H.log || []).push([Date.now() % 100000, conn ? conn.node : '', what]);
    if (H.log.length > 30) H.log.shift();
  }
  function hornErr(H, node, e) {
    hornLog(H, null, 'err ' + node + ' ' + ((e && (e.message || String(e))) || '?'));
    (H.errs = H.errs || []).push({ t: Date.now(), node: node, err: (e && (e.message || String(e))) || '?', status: e && e.status });
    if (H.errs.length > 12) H.errs.shift();
  }
  function hornNoNode() { var e = new Error(T('Gerade ist kein Anruf-Knoten erreichbar – bitte gleich noch einmal.')); e.noNode = true; return e; }
  // Frische Kandidaten vom Server (avoid: diese Knoten nicht), node: dort den Endpunkt eintragen
  function hornCands(R, node, avoid) {
    var b = { device: myDev().id, dev_class: mobile ? 'mobile' : 'desktop', avoid: avoid || [] };
    if (node) b.node = node;
    return api('POST', '/api/calls/' + R.id + '/horn', b).catch(function (e) {
      // Horn-Fix: 429 = zu viele Abrufe, kein "kein Knoten" - Retry-After merken (hornRecover wartet so lange)
      var ra = window.SagaHorn && window.SagaHorn.retryAfterMs ? window.SagaHorn.retryAfterMs(e) : 0;
      if (ra && R.horn) R.horn.raUntil = Date.now() + ra;
      throw e;
    }).then(function (r) {
      if (R.horn) R.horn.fedErr = (r.horn && r.horn.error) || '';   // P10: warum kein Knoten (anderer Server)
      if (R.horn) R.horn.fedWhy = (r.horn && r.horn.error && r.horn.fed && r.horn.fed.why) || '';   // Nr. 119: Grund fuer hornRetry
      return (r.horn && r.horn.candidates) || [];
    });
  }
  // Der Server antwortet mit 409, wenn der angefragte Knoten selbst in avoid steht (may_use): ihn hier herausnehmen
  // (Draining-Rueckfall auf den einzigen Knoten, spaete Kandidaten aus H.bad, Wiederaufbau zu rcKeep - Bugs-DB 2759)
  function hornFresh(R, cand, avoid) {
    return hornCands(R, cand.node, (avoid || []).filter(function (n) { return n !== cand.node; })).then(function (l) {
      var c = l.filter(function (x) { return x.node === cand.node; })[0];
      if (!c) throw hornNoNode();
      return c;
    });
  }

  // --- Verbindung zu einem Knoten: Beine, Ereigniskanal ------------------------------------------------------------------
  function hornGo(R, blk) {
    var H = R.horn || hornNew(R, blk);
    if (blk) { H.blk = blk; H.fedErr = blk.error || ''; }   // P10: kein Knoten fuer Geraete dieses Servers (Grund)
    if (!R.cam && R.local) { R.cam = R.local.getVideoTracks()[0] || null; drawCtl(R); drawMedia(R); }   // eigene Kamera (wie addLocal)
    (R.local ? R.local.getAudioTracks() : []).forEach(function (t) { t.enabled = R.mic; });
    status(R, T('Verbinde …'));
    return hornLib().then(function (F) {
      if (!live(R)) throw null;
      H.L = window.SagaHorn;
      H.X = F.create({ url: HORN_SRC });
      H.X.on('need', function (d) { hornAck(R, d.from, d.n, d.s, false); });
      H.X.on('vown', function (d) { H.vown[d.rid] = d.from; if (live(R)) hornDrawSoon(R); });
      return H.X.own('start');
    }).then(function (k) {
      H.key = k;
      hornKeys(R);                                     // Schluessel an alle (parallel zum Verbindungsaufbau)
      H.q.splice(0).forEach(function (d) { hornSig(R, d); });
      return hornStart(R, (H.blk && H.blk.candidates) || [], 'join');
    }).catch(function (e) {
      if (!live(R) || e === null) return;
      if (e && (e.noNode || e.status === 429)) { hornRetry(R, 'join', e); return; }   // 429: Retry-After abwarten
      fail(R, (e && e.message) || T('Verbindung nicht aufgebaut: {err}', { err: '?' }));
    });
  }
  // Kandidaten messen, nach Punktzahl ordnen, der Reihe nach versuchen. why: join | lost | draining | better | retry
  function hornStart(R, cands, why) {
    var H = R.horn;
    cands = cands.filter(function (c) { return !hornBad(H, c.node) || cands.length === 1 || c.node === H.rcKeep; });
    if (!cands.length) return Promise.reject(hornNoNode());
    var one = cands.length === 1, c0 = cands[0];
    // einziger Kandidat ohne UDP: gleich verbinden, Messung nur fuer die Anzeige; mit UDP erst messen (UDP-Probe, <= 800 ms).
    // 2.5 Grundsatz Y (Pruefer, ~0,8 s Aufpreis): einziger Kandidat mit UDP beim Beitritt - UDP sofort versuchen, die Probe
    // laeuft parallel und setzt nur die Frist (hornOpen/hornConnect gate): eindeutig kein UDP -> gleich TCP wie bisher nach
    // der Probe, UDP bzw. "unklar" -> dieselbe Frist wie bisher ab Probe-Ende. Nie spaeter als vorher, mit UDP ohne Warten.
    // Nicht beim Wiederaufbau und nicht fuer den Wettlauf UDP|Tunnel (Knoten im Tunnel-Betrieb: Vorsprung aus der Messung).
    var fast = why === 'join' && one && !!(c0.udp && c0.tokens && c0.tokens.both);
    var m = (one && !c0.udp) || fast ? Promise.resolve(null) : hornMeasure(R, cands);
    if (one && !c0.udp) hornMeasure(R, cands);
    if (fast) {                                         // Probe je Knoten (Pruefer pruef-yg F2, SagaHorn.fastProbe)
      var fp = hornMeasure(R, cands), fo = H.fastP = { node: c0.node, p: fp };
      var clr = function () { if (H.fastP === fo) H.fastP = null; };
      fp.then(clr, clr);
    } else H.fastP = null;                              // Wiederaufbau/Wechsel: die Probe des Beitritts gilt nicht mehr
    return m.then(function (mm) {
      if (!live(R)) throw null;
      var fd = hornFramesDev(H);                       // B2 (F1b): nur ueber den Rahmen-Weg erreichbare Knoten hinten an
      var list = one ? cands : H.L.rank(cands, mm, true, fd).map(function (x) { return x.cand; });
      H.ranked = list.map(function (c) { return { node: c.node, score: one ? null : H.L.scoreSure(mm[c.node], c, true, fd) }; });
      // Bugs-DB 2357: Wahl mit Punkten in die Diagnose (warum ein Geraet z. B. am Tunnel-Knoten statt am Knoten des Anrufs landet)
      if (!one) diagEv(R, 'switch', 'wahl ' + why + ' ' + H.ranked.map(function (x, i) { return x.node.split('.')[0] + (list[i].here ? '*' : '') + '=' + x.score; }).join(' '));
      return hornTry(R, list, why, 0);
    });
  }
  function hornTry(R, list, why, i) {
    var H = R.horn, c = list[i];
    if (!c) return Promise.reject(hornNoNode());
    var first = (((H.blk && H.blk.candidates) || [])[0] || {}).node;
    // Join mit dem vom Server vorgemerkten Knoten: Token behalten, solange sie juenger als 30 s sind (gelten 60 s);
    // sonst Knoten melden und frische Token holen
    var young = c.exp && c.exp * 1000 - Date.now() > HORN_FRESH_MS;
    var fresh = why === 'join' && i === 0 && c.node === first && !c.used && young ? Promise.resolve(c) : hornFresh(R, c, hornAvoid(H));
    return fresh.then(function (c2) { c2.used = true; return hornOpen(R, c2); }).then(function (conn) {
      hornAdopt(R, conn, why);
      return conn;
    }, function (e) {
      if (!live(R) || e === null) throw null;
      hornErr(H, c.node, e);
      (H.tried = H.tried || {})[c.node] = true;       // Horn-Fix: fuer POST /direct (avoid)
      if (e && e.status === 404) throw new Error(T('Der Anruf ist schon beendet.'));
      H.bad[c.node] = Date.now() + HORN_BAD_MS;
      var nx = list[i + 1];
      if (nx) hornNote(R, T('Knoten {node} ist nicht erreichbar – versuche {next} …', { node: c.node, next: nx.node }));
      return hornTry(R, list, why, i + 1);
    });
  }
  // Weg waehlen: UDP (wenn der Knoten udp_ok meldet und die UDP-Probe klappt), sonst ICE-TCP, dann TURN-TLS.
  // 2.5: cand.tcp === false (Knoten hinter einer TLS-Durchreiche, "Ein Port") - kein ICE-TCP, gleich TURN-TLS
  function hornOpen(R, cand) {
    var H = R.horn, m = H.meas[cand.node], fp = !m && H.L.fastProbe(H.fastP, cand.node);
    var wait = function () { return fp.then(function () { if (!live(R)) throw null; return hornOpen(R, cand); }); };   // mit Messung
    var fast = !!(fp && cand.udp && cand.tokens && cand.tokens.both);   // 2.5 Y: UDP sofort, Probe parallel (hornStart)
    if (fp && !fast) return wait();
    var udp = fast || !!(cand.udp && cand.tokens && cand.tokens.both && m && (m.udp != null || m.udpMaybe));
    // Frist fuer UDP nach der Probe (wie bisher): Antwort -> HORN_WAIT_UDP, unklar -> 1500 ms, eindeutig nein -> naechster Weg
    var gate = fast ? fp.then(function (mm) { var x = mm && mm[cand.node]; return !x ? 0 : x.udp != null ? HORN_WAIT_UDP : x.udpMaybe ? 1500 : 0; }) : null;
    var tun = cand.ws === true && hornTunnel(), frm = !tun && hornFrames(H, cand);
    if (tun || frm) {                                   // 2.5 A3: Mac-Huelle mit Tunnel bzw. B2: Browser, Rahmen-Weg (Vertrag S12.5)
      var w = H.L.ways(cand, udp);
      if (gate && !(w.race.length === 1 && w.race[0] === 'udp')) return wait();   // Wettlauf UDP|Tunnel: Vorsprung aus der Messung
      return hornOpenWays(R, cand, w, m, gate);
    }
    var noTcp = cand.tcp === false;
    var noTls = cand.tls === false;                     // 2.5 A3: Tunnel-Betrieb hinter einem TLS-beendenden Proxy - im Browser nur UDP
    var p = udp ? hornConnect(R, cand, 'udp', fast ? window.SagaHorn.K.PROBE_MS + HORN_WAIT_UDP : m.udp != null ? HORN_WAIT_UDP : 1500, fast ? { gate: gate } : null)
      .catch(function (e) { if (e === null || noTcp) throw e; return hornConnect(R, cand, 'tcp'); })
      : noTcp ? Promise.reject({ tcpOff: true }) : hornConnect(R, cand, 'tcp');
    return p.catch(function (e) {
      if (e === null || (e && (e.status === 404 || e.status === 429))) throw e;      // beendet bzw. voll/Leeren: naechster Kandidat
      if (noTls) throw new Error(T('Dieser Anruf-Knoten ist hinter dem Proxy nur für die Apps erreichbar.'));
      return hornFresh(R, cand, hornAvoid(H)).then(function (c2) { return hornConnect(R, c2, 'turn'); });
    });
  }
  // 2.5 A3: Medien-Tunnel der Mac-Huelle (sagaHost.tunnel, static/host.js) - null im Browser bzw. ohne Faehigkeit "tunnel"
  function hornTunnel() { try { return window.sagaHost && window.sagaHost.tunnel ? window.sagaHost.tunnel() : null; } catch (e) { return null; } }
  // 2.5 B2 (Pruefer F6): WebKit (Safari, jeder Browser auf iPhone/iPad, WKWebView) meldet vorerst kein frames - der Rahmen-Weg
  // ist dort ungeprueft; WebKit telefoniert wie vor B2 (direkt bzw. Knoten ueber UDP/TURN-TLS, die Mac-Huelle ueber ihre
  // Bruecke mit ws). Eine Faehigkeitsprobe trennt WebKit nicht (RTCRtpScriptTransform, captureStream und AudioContext gibt es
  // dort auch) - deshalb navigator.vendor ("Apple Computer, Inc." in Safari, iOS-Browsern und WKWebView), als Rueckhalt der UA:
  // iOS-Kennungen bzw. AppleWebKit ohne Chrome/Chromium/Edge/Opera (Blink nennt immer "Chrome/", Gecko nie "AppleWebKit/").
  // Bei jedem Aufruf neu gelesen (keine Zwischenspeicherung - tests/browser_b2_frames.js stellt UA/vendor im Lauf um).
  function hornWebKit() {
    var n = window.navigator || {}, ua = String(n.userAgent || '');
    if (n.vendor === 'Apple Computer, Inc.') return true;
    if (/\b(?:CriOS|FxiOS|EdgiOS|OPiOS)\//.test(ua) || /\b(?:iPhone|iPad|iPod)\b/.test(ua)) return true;
    return /AppleWebKit\//.test(ua) && !/(?:Chrome|Chromium|Edg|OPR)\//.test(ua);
  }
  // 2.5 B2 (Vertrag S12): Rahmen-Weg im Browser - Encoded Transform (Script), WebSocket, Canvas-Erfassung, AudioContext
  function hornFramesCan() {
    return !hornWebKit() && typeof RTCRtpScriptTransform === 'function' && typeof WebSocket === 'function' && !!(window.AudioContext || window.webkitAudioContext) &&
      !!(window.HTMLCanvasElement && HTMLCanvasElement.prototype.captureStream);
  }
  // Nimmt dieses Geraet fuer den Weg ws den Rahmen-Weg? (Server-Faehigkeit, kein Huellen-Tunnel, Encoded Transform als Script)
  function hornFramesDev(H) {
    return !!(!hornTunnel() && feat('frames') && hornFramesCan() && H && H.X && H.X.mode === 'script');
  }
  // Weg ws ueber den Rahmen-Weg fuer diesen Kandidaten? (Knoten bietet ws + frames, Geraet wie oben)
  function hornFrames(H, cand) {
    return !!(cand && cand.ws === true && cand.frames === true && hornFramesDev(H));
  }
  function hornFinal(e) { return e === null || !!(e && (e.status === 404 || e.status === 429)); }   // aufgelegt/beendet, voll/Leeren
  // Wege mit Tunnel (Vertrag S5, SagaHorn.ways): Tunnel-Betrieb UDP | ws im Wettlauf, sonst UDP -> TCP -> TLS -> ws
  function hornOpenWays(R, cand, w, m, gate) {
    var H = R.horn, udpWait = m && m.udp != null ? HORN_WAIT_UDP : 1500, i = 0;
    var used = w.race.indexOf('ws') >= 0;                // Ton-/Bild-Token schon am Knoten benutzt -> danach frische
    hornLog(H, null, 'wege ' + cand.node + ' ' + w.race.join('|') + (w.then.length ? ' > ' + w.then.join('>') : ''));
    var first = !w.race.length ? Promise.reject({ none: true })
      : w.race.length > 1 ? hornRace(R, cand, udpWait, m && m.udp != null ? H.L.K.WS_HEAD_UDP : H.L.K.WS_HEAD_UDP_MAYBE)
      : gate ? hornConnect(R, cand, 'udp', window.SagaHorn.K.PROBE_MS + HORN_WAIT_UDP, { gate: gate })   // 2.5 Y: Probe parallel (hornOpen)
      : hornConnect(R, cand, w.race[0], w.race[0] === 'udp' ? udpWait : 0);
    var next = function (e) {
      if (hornFinal(e)) throw e;
      var p = w.then[i++];
      if (!p) throw (e && !e.none) ? e : new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'ws' }));
      var c = p === 'turn' || used ? hornFresh(R, cand, hornAvoid(H)) : Promise.resolve(cand);
      used = true;
      return c.then(function (c2) { return hornConnect(R, c2, p); }).catch(next);
    };
    return first.catch(next);
  }
  // A3 "Happy Eyeballs" (wie hornRace der Apps): UDP sofort, der Tunnel nach head ms bzw. sobald UDP vorher scheitert. Die
  // erste verbundene Verbindung gewinnt, die andere wird geschlossen (auch im Aufbau)
  function hornRace(R, cand, udpWait, head) {
    var H = R.horn;
    return new Promise(function (ok, bad) {
      var done = false, fails = [], made = [], wsOn = false, t = null;
      var end = function (c) { done = true; clearTimeout(t); made.forEach(function (x) { if (x !== c) hornConnClose(R, x); }); };
      var won = function (c) { if (done) { hornConnClose(R, c); return; } end(c); hornLog(H, c, 'wettlauf ' + c.path + ' gewinnt'); ok(c); };
      var lost = function (e) {
        fails.push(e);
        if (done || fails.length < 2) return;
        end(null);
        var st = fails.filter(hornFinal);
        bad(st.length ? st[0] : e);
      };
      var ws = function () {
        if (wsOn) return;
        wsOn = true; clearTimeout(t);
        if (done) return;
        hornConnect(R, cand, 'ws', 0, { side: true, made: made }).then(won, lost);
      };
      hornConnect(R, cand, 'udp', udpWait, { made: made }).then(won, function (e) {
        if (hornFinal(e) && !done) { end(null); bad(e); return; }
        ws(); lost(e);
      });
      t = setTimeout(ws, head);
    });
  }
  function hornConnect(R, cand, path, waitMs, opt) {
    var H = R.horn;
    var conn = { key: 'c' + (++H.seq), cand: cand, node: cand.node, url: cand.url, path: path, legs: {}, peers: {}, csrc: {}, csrcKey: '',
                 created: Date.now(), up: 0, rx: 0, dead: false, audios: [], rtts: [], pingN: 0, pings: {}, state: 'ok', ws: null };
    opt = opt || {};
    if (opt.side) H.side = conn; else H.next = conn;
    if (opt.made) opt.made.push(conn);
    // TURN-TLS und Tunnel (A3, Vertrag S2/F3): Zugangsdaten per POST /api/sfu/turn mit dem Ton-Token, ein Satz fuer beide Leitungen
    // 2.5 B2: Weg ws ohne Huellen-Tunnel = Rahmen-Weg; statt Zugangsdaten zuerst die lokale Schleife (Medien-Token im join)
    var turnP = path === 'ws' && !hornTunnel() ? hornFramesLoop(R, conn)
      : path === 'turn' || path === 'ws' ? hornFetch(cand.url + '/api/sfu/turn', { token: cand.tokens.audio }) : Promise.resolve(null);
    var roles = path === 'udp' ? ['both'] : ['audio', 'video'];
    return turnP.then(function (turn) {
      return Promise.all(roles.map(function (role) { return hornLeg(R, conn, role, path, turn); }));
    }).then(function () {
      return new Promise(function (ok, bad) {
        var wait = waitMs || (path === 'udp' ? HORN_WAIT_UDP : path === 'tcp' || path === 'ws' ? HORN_WAIT_TCP : HORN_WAIT_TURN);   // ws: WS steht schon
        var late = function () { conn.onUp = null; var e = new Error('timeout'); e.timeout = true; bad(e); }, t = setTimeout(late, wait);
        conn.onUp = function (good) { clearTimeout(t); conn.onUp = null; if (good) ok(conn); else { var e = new Error('failed'); bad(e); } };
        // 2.5 Y: Frist erst mit dem Ergebnis der parallelen Probe (ms ab jetzt, 0 = gleich aufgeben -> naechster Weg)
        if (opt.gate) opt.gate.then(function (ms) { if (!conn.onUp) return; clearTimeout(t); if (ms > 0) t = setTimeout(late, ms); else late(); });
        hornConnState(R, conn);
      });
    }).then(function (c) { if (!live(R)) { hornConnClose(R, conn); throw null; } return c; }, function (e) {
      hornConnClose(R, conn);
      if (H.next === conn) H.next = null;
      if (H.side === conn) H.side = null;
      throw live(R) ? e : null;
    });
  }
  function hornAudioTrack(R) { return R.mix ? R.mix.out : (R.local ? R.local.getAudioTracks()[0] : null) || null; }
  function hornLeg(R, conn, role, path, turn) {
    if (path === 'ws' && !hornTunnel()) return hornLegFrames(R, conn, role);   // 2.5 B2
    var H = R.horn, cand = conn.cand, cf = { bundlePolicy: 'max-bundle', rtcpMuxPolicy: 'require' };
    if (H.X.mode === 'streams') cf.encodedInsertableStreams = true;
    if (turn && path === 'turn') {
      var u = new URL(cand.url);
      cf.iceServers = [{ urls: 'turns:' + u.hostname + ':' + (u.port || 443) + '?transport=tcp', username: turn.username, credential: turn.credential }];
      cf.iceTransportPolicy = 'relay';
    }
    var pc = new RTCPeerConnection(cf), st = R.local || new MediaStream(), L = { role: role, pc: pc, id: null, recv: [], aud: [], vid: [], slots: [], est: 0 }, i, t;
    conn.legs[role] = L;
    var recv = function (kind) {
      var x = pc.addTransceiver(kind, { direction: 'recvonly' }); x.rid = ++H.rseq; H.X.receiver(x.receiver, kind, '*', conn.key, x.rid);
      if (kind === 'video' && path !== 'udp') { try { if ('jitterBufferTarget' in x.receiver) x.receiver.jitterBufferTarget = 150; } catch (e) { /* aelterer Browser */ } }
      L.recv.push(x); (kind === 'audio' ? L.aud : L.vid).push(x);
      return x;
    };
    if (role !== 'video') {                             // Ton-Leitung bzw. UDP-Weg: eigener Ton + 3 Tonplaetze
      L.tr = pc.addTransceiver(hornAudioTrack(R) || 'audio', { direction: 'sendonly', streams: [st] });
      H.X.sender(L.tr.sender, 'audio');                // vor der Verhandlung: kein Rahmen geht unverschluesselt raus
      for (i = 0; i < 3; i++) recv('audio');
    }
    if (role !== 'audio') {
      // Simulcast (NODE.md): TCP-Wege l = 1/4, 20 fps L1T2 (Kacheln, der Knoten nimmt 10 fps), m = voll, 30 fps L1T3;
      // UDP zusaetzlich h (m dann halbe Groesse). A1: auf TCP/TLS Obergrenzen je Weg (TLS niedriger als ICE-TCP)
      var tx = H.L.K.TX[path] || H.L.K.TX.tcp;
      var enc = path === 'udp' ? [
        { rid: 'l', scaleResolutionDownBy: 4, maxBitrate: 150000, maxFramerate: 20, scalabilityMode: 'L1T2' },
        { rid: 'm', scaleResolutionDownBy: 2, maxBitrate: 500000, maxFramerate: 30, scalabilityMode: 'L1T3' },
        { rid: 'h', scaleResolutionDownBy: 1, maxBitrate: 1500000, maxFramerate: 30, scalabilityMode: 'L1T3' }] : [
        { rid: 'l', scaleResolutionDownBy: 4, maxBitrate: tx.l * 1000, maxFramerate: 20, scalabilityMode: 'L1T2' },
        { rid: 'm', scaleResolutionDownBy: 1, maxBitrate: tx.m * 1000, maxFramerate: 30, scalabilityMode: 'L1T3' }];
      L.cam = pc.addTransceiver(R.cam || 'video', { direction: 'sendonly', streams: [st], sendEncodings: enc });
      H.X.sender(L.cam.sender, 'video');
      // Bildschirm: eigener Sender (mid an den Knoten: screen_mid), UDP wie 2.4 relay-udp, TCP/TLS gedeckelt (A1, SagaHorn.K.TX);
      // hornTuneCam setzt danach Stufe, Aufloesung und das Abschalten von m
      var sr = path === 'udp' ? RATES['relay-udp'] : { screen: tx.screen, screenFps: tx.screenFps };
      L.scr = pc.addTransceiver(R.screen || 'video', { direction: 'sendonly', sendEncodings: [{ maxBitrate: sr.screen * 1000, maxFramerate: sr.screenFps }] });
      H.X.sender(L.scr.sender, 'video');
      recv('video');                                   // Sprecher
      recv('video');                                   // Bildschirm
      for (i = 0; i < HORN_TILES; i++) recv('video');  // Kacheln (Last-N)
    }
    pc.onconnectionstatechange = function () { hornConnState(R, conn); };
    // 2.5 A3: Tunnel je Leitung - WS gleich (parallel zu Angebot und POST /api/sfu/leg, Vertrag 7), Lauscher erst vor der Antwort
    var tun = path === 'ws' ? hornTunnel() : null, tunP = null;
    if (path === 'ws') {
      if (!tun || !turn) return Promise.reject(new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'ws' })));
      tunP = tun.open(role, cand.url, turn.username, turn.credential).then(function (id) {
        if (conn.dead || conn.legs[role] !== L || !live(R)) { tun.close(id); throw null; }
        L.tun = { id: id, close: tun.close };
        return id;
      }, function (e) {
        var why = String((e && e.message) || 'ws').slice(0, 120);
        if (live(R)) { diagEv(R, 'path', why); hornLog(H, conn, why); }
        throw new Error(why);
      });
      tunP.catch(function () { /* wird unten ausgewertet */ });
    }
    var post = function (c) {
      return hornFetch(c.url + '/api/sfu/leg', { token: c.tokens[role], path: path, offer: pc.localDescription.sdp, audio: role !== 'video' ? 3 : 0,
                                                speaker: role !== 'audio', screen: role !== 'audio', tiles: role !== 'audio' ? HORN_TILES : 0,
                                                device: mobile ? 'mobile' : 'desktop', screen_mid: L.scr ? String(L.scr.mid) : '' });
    };
    return pc.createOffer().then(function (o) { return pc.setLocalDescription(o); }).then(function () {
      return post(cand).catch(function (e) {             // 401 (Token abgelaufen/benutzt): einmal mit frischem Token
        if (!e || e.status !== 401 || !live(R)) throw e;
        return hornFresh(R, cand, hornAvoid(H)).then(post);
      });
    }).then(function (res) {
      if (!live(R) || conn.legs[role] !== L || conn.dead) { try { pc.close(); } catch (e) { /* zu */ } throw null; }
      L.id = res.id; conn.mine = res.csrc; L.slots = res.slots || []; conn.state = res.state || 'ok';
      hornPeersIn(R, conn, res.peers || {});
      if (!tunP) return pc.setRemoteDescription({ type: 'answer', sdp: res.answer });
      return tunP.then(function (id) {                   // WS steht (sonst Fehler: naechster Weg)
        if (!live(R) || conn.legs[role] !== L || conn.dead) throw null;
        if (!H.L.bendable(res.answer)) { hornLog(H, conn, 'ws ohne TCP-Kandidat'); throw new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'ws' })); }
        return tun.listen(id);                           // Lauscher erst jetzt (Vertrag 6)
      }).then(function (port) {
        return pc.setRemoteDescription({ type: 'answer', sdp: H.L.bend(res.answer, port) });
      });
    }).then(function () {
      hornEvents(R, conn, L);
      hornAudioEls(R, conn); hornMap(R); hornDraw(R);
    });
  }
  // 2.5 Uebergabe (L3): Ton-Bein der aktuellen Verbindung mit frischen Token neu aufbauen (nach POST /promote: mit Ton-Recht).
  // Gleiche leg_ref -> der Knoten ersetzt das alte Bein; das alte wird hier erst nach dem Verbinden des neuen geschlossen.
  // blk = horn-Block der promote-Antwort (sonst frische Token ueber POST /horn).
  function hornReAudio(R, blk) {
    var H = R.horn, conn = H && H.cur;
    if (!conn || conn.dead) return Promise.resolve();
    var role = conn.legs.both ? 'both' : 'audio', old = conn.legs[role];
    if (!old) return Promise.resolve();
    var c0 = ((blk && blk.candidates) || []).filter(function (x) { return x.node === conn.node; })[0];
    var p = c0 && !c0.used ? Promise.resolve(c0) : hornFresh(R, conn.cand, hornAvoid(H));
    var L;
    return p.then(function (cand) {
      cand.used = true; conn.cand = cand;
      return conn.path === 'turn' || conn.path === 'ws' ? hornFetch(cand.url + '/api/sfu/turn', { token: cand.tokens.audio }) : null;
    }).then(function (turn) {
      if (!live(R) || conn.dead) throw null;
      old.replaced = true;
      var q = hornLeg(R, conn, role, conn.path, turn);
      L = conn.legs[role]; L.pend = true;                // hornMon: noch nicht verbunden ist hier kein Verbindungsverlust
      return q;
    }).then(function () {
      return new Promise(function (ok) {
        var t0 = Date.now(), iv = setInterval(function () {
          var st = L.pc.connectionState;
          if (st === 'connected' || st === 'failed' || st === 'closed' || Date.now() - t0 > 8000 || !live(R)) { clearInterval(iv); ok(st === 'connected'); }
        }, 100);
      });
    }).then(function (up) {
      L.pend = false;
      if (!up) throw new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'audio' }));
      hornLegDrop(R, conn, old);
      if (conn.ws === null && L.ws) conn.ws = L.ws;
      hornAudioEls(R, conn); hornMic(R); hornDraw(R);
    }, function (e) {
      // neues Bein ging nicht: altes behalten (der Knoten hat es nur ersetzt, wenn das neue angenommen wurde)
      if (L && conn.legs[role] === L && L !== old) { try { L.pc.close(); } catch (x) { /* zu */ } if (L.ws) { try { L.ws.close(); } catch (x) { /* zu */ } } hornTunClose(L); conn.legs[role] = old; }
      old.replaced = false;
      throw e;
    });
  }
  function hornTunClose(L) { if (L && L.tun) { var t = L.tun; L.tun = null; try { t.close(t.id); } catch (e) { /* zu */ } } }

  // --- 2.5 B2: Rahmen-Weg (Vertrag S12, static/horn-frames.js) ---------------------------------------------------------------
  // Je Knoten-Verbindung eine lokale Schleife (zwei PeerConnections im Tab) fuer Senden und Empfangen, zwei WebSockets (Ton,
  // Bild) an /api/sfu/ws der Saga-Adresse. Die Beine sehen fuer den Rest von calls.js aus wie gewohnt: L.tr/L.scr sind echte
  // Sender der Schleife, L.cam fasst die Schichten l/m wie einen Simulcast-Sender, L.recv sind die Empfaenger der Schleife
  // (Reihenfolge = Plaetze am Knoten), L.pc gibt Zustand und Statistik (RTT des WebSockets als candidate-pair).
  function hornFramesLoop(R, conn) {
    var H = R.horn;
    return hornScript(HORN_FRAMES, function () { return !!window.SagaHornFrames; }).then(function () {
      if (!live(R) || conn.dead) throw null;
      var tx = H.L.K.TX.ws || H.L.K.TX.tcp;
      conn.fr = window.SagaHornFrames.create(H.X, { key: conn.key, url: HORN_FRAMES, tiles: HORN_TILES, audioTrack: hornAudioTrack(R),
                                                    camTrack: R.cam || null, screenTrack: R.screen || null, tx: tx, jb: 150,
                                                    rseq: function () { return ++H.rseq; } });
      conn.fr.cfg(tx.m, 150);
      conn.fr.onRate = function (k) { if (conn.fr) { conn.fr.applyRate(); if (conn === H.cur) diagEv(R, 'tx', 'ws m=' + k + 'k'); } };
      conn.fr.ready.catch(function (e) { hornLog(H, conn, 'schleife ' + ((e && e.message) || '?')); hornConnState(R, conn); });
      return null;
    });
  }
  function hornFramesPC(R, conn, L) {
    var pc = {
      onconnectionstatechange: null,
      get connectionState() {
        var F = conn.fr;
        if (L.mine || !F) return 'closed';
        if (F.state === 'failed' || L.st === 'failed') return 'failed';
        if (L.st === 'connected' && F.state === 'up') return 'connected';
        return L.st === 'new' ? 'new' : 'disconnected';
      },
      fire: function () { if (pc.onconnectionstatechange) { try { pc.onconnectionstatechange(); } catch (e) { /* weiter */ } } },
      close: function () { L.mine = true; if (L.wsH) L.wsH.close(); },
      // Statistik wie eine PeerConnection: Empfaenger dieses Beins (pcY), eigene Sender (pcX), RTT des WebSockets
      getStats: function () {
        var F = conn.fr, m = new Map();
        if (!F) return Promise.resolve(m);
        var snd = L.role === 'audio' ? [F.tx.audio] : [F.tx.l, F.tx.m, F.tx.screen];
        var all = L.recv.map(function (x) { return x.receiver.getStats().then(function (r) { r.forEach(function (v, k) { m.set('y' + k, v); }); }); })
          .concat(snd.map(function (x) { return x.sender.getStats().then(function (r) { r.forEach(function (v, k) { m.set('x' + k, v); }); }); }));
        return Promise.all(all).catch(function () { /* Teilstatistik */ }).then(function () {
          var st = F.st[L.role];
          if (st && st.rtt != null) m.set('ws-cp', { id: 'ws-cp', type: 'candidate-pair', nominated: true, state: 'succeeded', currentRoundTripTime: st.rtt / 1000 });
          return m;
        });
      }
    };
    return pc;
  }
  function hornFramesJoin(R, conn, L, cand) {
    var H = R.horn, F = conn.fr;
    var post = function (c) {
      var j = L.role === 'audio' ? { t: 'join', v: 1, token: c.tokens.audio, audio: 3, device: mobile ? 'mobile' : 'desktop' }
        : { t: 'join', v: 1, token: c.tokens.video, speaker: true, screen: true, tiles: HORN_TILES, device: mobile ? 'mobile' : 'desktop' };
      var h = F.open(L.role, c.url.replace(/^http/, 'ws') + '/api/sfu/ws', j);
      return h.ok.then(function (ok) { return { h: h, ok: ok }; }, function (e) {
        // Fehlercodes (S12.2) wie die Antworten von POST /api/sfu/leg: beendet -> 404, voll -> 429, Zugang -> 401
        var code = (e && e.code) || '', x = new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'ws ' + (code || e.close || '?') }));
        x.status = code === 'room' ? 404 : code === 'limit' ? 429 : code === 'auth' ? 401 : 0;
        if (live(R)) { diagEv(R, 'path', 'ws ' + (code || e.close || '?')); hornLog(H, conn, 'ws ' + L.role + ' ' + (code || e.close)); }
        throw x;
      });
    };
    return post(cand).catch(function (e) {                // 401 (Token abgelaufen/benutzt): einmal mit frischem Token
      if (!e || e.status !== 401 || !live(R)) throw e;
      return hornFresh(R, cand, hornAvoid(H)).then(post);
    }).then(function (r) {
      if (!live(R) || conn.legs[L.role] !== L || conn.dead || L.mine) { r.h.close(); throw null; }
      L.wsH = r.h; L.id = r.ok.id; conn.mine = r.ok.csrc; L.slots = r.ok.slots || []; conn.state = r.ok.state || 'ok';
      L.st = 'connected'; L.pc.fire();
      hornPeersIn(R, conn, r.ok.peers || {});
      r.h.on(function (code, cc) { hornFramesLost(R, conn, L, code, cc); });
    });
  }
  function hornLegFrames(R, conn, role) {
    var H = R.horn, F = conn.fr;
    if (!F) return Promise.reject(new Error(T('Verbindung nicht aufgebaut: {err}', { err: 'ws' })));
    var L = { role: role, id: null, recv: [], aud: [], vid: [], slots: [], est: 0, frames: true, st: 'new', wsH: null };
    L.pc = hornFramesPC(R, conn, L);
    L.pc.onconnectionstatechange = function () { hornConnState(R, conn); };
    if (role === 'audio') L.tr = F.tx.audio; else { L.cam = F.cam; L.scr = F.tx.screen; }
    conn.legs[role] = L;
    return F.ready.then(function () {
      if (!live(R) || conn.dead || conn.legs[role] !== L) throw null;
      if (role === 'audio') { L.aud = F.rx.audio.slice(); L.recv = L.aud.slice(); } else { L.vid = F.rx.video.slice(); L.recv = L.vid.slice(); }
      return hornFramesJoin(R, conn, L, conn.cand);
    }).then(function () {
      hornEvents(R, conn, L);
      hornAudioEls(R, conn); hornMap(R); hornDraw(R);
    });
  }
  // WebSocket einer Leitung unerwartet zu (Netzwechsel, Proxy-Neustart): sofort mit frischem Token neu (gleiche leg_ref ->
  // der Knoten ersetzt das Bein), dann nach 0,5/1 s; scheitert das, gilt das Bein als weg (hornMon baut neu auf)
  function hornFramesLost(R, conn, L, code, cc) {
    var H = R.horn;
    if (!live(R) || conn.dead || conn.legs[L.role] !== L || L.mine || L.replaced) return;
    diagEv(R, 'path', 'ws zu ' + L.role + ' ' + (code || cc || '?'));
    hornLog(H, conn, 'ws zu ' + L.role + ' ' + (code || cc));
    if (L.ws) { var w = L.ws; L.ws = null; w.onclose = null; w.onmessage = null; if (conn.ws === w) conn.ws = null; try { w.close(); } catch (e) { /* zu */ } }
    if (code === 'room' || code === 'auth' || cc === 4404 || cc === 4401 || (L.rc || 0) >= 3) { L.st = 'failed'; L.pc.fire(); return; }
    L.st = 'disconnected'; L.pc.fire();
    var n = L.rc = (L.rc || 0) + 1;
    setTimeout(function () {
      if (!live(R) || conn.dead || conn.legs[L.role] !== L || L.mine) return;
      hornFresh(R, conn.cand, hornAvoid(H)).then(function (c2) {
        if (!live(R) || conn.dead || conn.legs[L.role] !== L) throw null;
        c2.used = true; conn.cand = c2;
        return hornFramesJoin(R, conn, L, c2);
      }).then(function () {
        L.rc = 0; hornLog(H, conn, 'ws wieder ' + L.role); diagEv(R, 'path', 'ws wieder ' + L.role);
        hornEvents(R, conn, L);
      }, function (e) {
        if (e === null || !live(R) || conn.legs[L.role] !== L) return;
        hornFramesLost(R, conn, L, (e && e.status === 404) ? 'room' : '', 0);
      });
    }, n === 1 ? 0 : 500 * (n - 1));
  }
  // Eine Leitung einer Verbindung schliessen (beim Knoten abmelden), die Verbindung bleibt
  function hornLegClose(R, conn, role) {
    var H = R.horn, L = conn.legs[role];
    if (!L) return;
    delete conn.legs[role];
    L.replaced = true;                                 // Ereigniskanal (onclose) nicht neu verbinden, Meldungen nicht mehr verarbeiten
    if (L.id && !conn.closed && !R.done && !R.ending) hornFetch(conn.url + '/api/sfu/leg/' + encodeURIComponent(L.id), null, 'DELETE').catch(function () {});
    hornLegDrop(R, conn, L);
    if (H) hornLog(H, conn, 'zu ' + role);
  }
  function hornLegDrop(R, conn, L) {
    var H = R.horn;
    hornTunClose(L);
    if (L.ws) { var w = L.ws; L.ws = null; if (conn.ws === w) conn.ws = null; try { w.close(); } catch (e) { /* zu */ } }
    try { L.pc.close(); } catch (e) { /* zu */ }
    (L.recv || []).forEach(function (x) { if (H) delete H.vown[x.rid]; });
    conn.audios = conn.audios.filter(function (a) {
      if ((L.aud || []).indexOf(a._tr) < 0) return true;
      a.srcObject = null; a.remove(); return false;
    });
  }
  // Grund eines Schichtwechsels (Knoten-Slot why/src_kbit/live_ms/hold_ms, nur in der Meldung des Wechsels) fuer die Diagnose
  function hornWhy(x) {
    if (!x.why || !/^[a-z]{1,8}$/.test(x.why)) return '';
    var s = function (ms) { return Math.round((+ms || 0) / 100) / 10 + 's'; };
    return '!' + x.why + ',' + Math.round(+x.src_kbit || 0) + 'k,' + s(x.live_ms) + (x.hold_ms ? ',w' + s(x.hold_ms) : '');
  }
  // Probe des Knotens vor einem Schritt nach oben (Slot probe/probe_kbit/probe_why, nur in der Meldung des Ereignisses
  // selbst) fuer die Diagnose: ?start,1599k | ?ok,1599k | ?fail:gcc,1599k | ?abort:unklar,1599k
  function hornProbeTag(x) {
    if (!x.probe || !/^[a-z]{1,8}$/.test(x.probe)) return '';
    return '?' + x.probe + (x.probe_why && /^[a-z]{1,8}$/.test(x.probe_why) ? ':' + x.probe_why : '') + ',' + Math.round(+x.probe_kbit || 0) + 'k';
  }
  // Ereigniskanal je Bein: Teilnehmende/CSRC (sofort beim Beitritt), Belegung, Zustand des Knotens, Bein beendet, Ping
  function hornEvents(R, conn, L, again) {
    if (!window.WebSocket || !L.id || conn.dead) return;
    var ws, opened = false;
    try { ws = new WebSocket(conn.url.replace(/^http/, 'ws') + '/api/sfu/leg/' + encodeURIComponent(L.id) + '/events'); } catch (e) { return; }
    L.ws = ws;
    ws.onopen = function () { opened = true; };
    if (!conn.ws) conn.ws = ws;                        // Ping (RTT) ueber den ersten Kanal
    ws.onmessage = function (e) {
      var m; try { m = JSON.parse(e.data); } catch (x) { return; }
      if (!live(R) || conn.dead || L.replaced) return;   // L3: Bein durch ein neues mit gleicher leg_ref ersetzt
      if (m.t === 'hello' || m.t === 'peers') hornPeersIn(R, conn, m.peers || {});
      if (m.t === 'hello' || m.t === 'layout') {
        if (m.slots) L.slots = m.slots; L.est = m.est_kbit || L.est; hornMap(R); hornDraw(R);
        if (conn === R.horn.cur) {                      // Diagnose: Schichtbelegung (nur Aenderungen)
          var lay = L.role[0] + ' est=' + (m.est_kbit || 0) + ' ' + (L.slots || []).filter(function (x) { return x.class !== 'audio'; }).map(function (x) {
            return x.class[0] + x.i + ':' + (x.paused ? 'p' : (x.layer || '-') + (x.tid != null ? x.tid : '')) + (x.peer ? '@' + String(x.peer).slice(0, 4) : '') + hornWhy(x) + hornProbeTag(x);
          }).join(' ');
          if (lay !== L.layLast) { L.layLast = lay; diagEv(R, 'layers', lay); }
        }
      }
      if (m.t !== 'pong' && m.t !== 'layout') hornLog(R.horn, conn, m.t + (m.state ? ':' + m.state : '') + (m.why ? ':' + m.why : ''));
      if ((m.t === 'hello' || m.t === 'state') && m.state) {
        conn.state = m.state;
        if (m.state === 'draining' && R.horn.cur === conn) hornSwitch(R, 'draining');
      }
      if (m.t === 'closed') { conn.closed = m.why || 'zu'; if (R.horn.cur === conn) hornGone(R, conn); }
      if (m.t === 'pong' && conn.pings[m.n]) {
        conn.rtts.push(Math.round(performance.now() - conn.pings[m.n])); delete conn.pings[m.n];
        if (conn.rtts.length > 10) conn.rtts.shift();
      }
    };
    ws.onclose = function () {
      if (L.ws === ws) L.ws = null;
      if (conn.ws === ws) conn.ws = null;
      if (!live(R) || conn.dead || conn.closed || L.replaced) return;
      // Neuverbindung scheitert sofort (Knoten nimmt keine Verbindung mehr an): Knoten weg - nicht erst auf ICE warten
      if (again && !opened) { if (R.horn.cur === conn) { hornLog(R.horn, conn, 'events weg'); hornSwitch(R, 'lost'); } return; }
      // Kanal weg, Bein noch da (Netzwechsel): neu verbinden; sonst ueberwacht hornMon die PeerConnection
      setTimeout(function () { if (live(R) && !conn.dead && !L.ws) hornEvents(R, conn, L, true); }, 300);
    };
  }
  // Bein vom Knoten beendet: entfernt (Gastgeber) -> der Server meldet es; sonst wie Verbindung weg
  // Bughunt W08: auch "raum geschlossen" (Anruf vorbei) und "zu" erst beim Server nachfragen - sonst holte das Geraet
  // nach dem Auflegen der Gegenseite neue Kandidaten (409) und raeumte schon geschlossene Beine ab (404)
  function hornGone(R, conn) {
    if (conn.closed === 'entfernt' || conn.closed === 'raum geschlossen' || conn.closed === 'zu') {
      api('GET', '/api/calls/' + R.id + '?device=' + q(myDev().id)).then(function (r) {
        if (!live(R)) return;
        if (r.call.state === 'ended') remoteEnded(R, { reason: r.call.reason });
        else if (!(r.call.mine || []).length || (r.call.mine || []).indexOf(myDev().id) < 0) hornRemoved(R);
        else hornSwitch(R, 'lost');
      }).catch(function () { hornSwitch(R, 'lost'); });
      return;
    }
    hornSwitch(R, 'lost');
  }
  function hornPeersIn(R, conn, peers) {
    conn.peers = peers || {};
    hornMap(R);
    hornTuneCam(R, conn);
    // unbekannte Kennung (Geraet gerade beigetreten bzw. Knoten neu bereit): Teilnehmerliste einmal neu holen
    var H = R.horn, me_ = myDev().id, unknown = Object.keys(conn.peers).some(function (ref) {
      var d = hornDevOf(R, conn, ref); return !d && ref !== hornMyRef(R, conn);
    });
    if (unknown && Date.now() - H.rosterT > 2000) {
      H.rosterT = Date.now();
      api('GET', '/api/calls/' + R.id + '?device=' + q(me_)).then(function (r) { if (live(R)) rosterIn(R, r.call.legs, r.call); }).catch(function () {});
    }
  }
  // Bughunt P03 (wie die Apps seit 2.5, HornLogic.camActive): allein keine Kamera-Schicht senden, zu zweit ohne die kleine
  // Kachel-Schicht l (nur der Sprecher wird gezeigt) - spart Uplink und Akku; nur bei Aenderung neu setzen.
  // A1 (Labor 2.11.): auf TCP/TLS bleibt l auch zu zweit an (Ausweichschicht, wenn m die Rate nicht bekommt), m und der
  // Bildschirm folgen der Stufe aus der RTT (SagaHorn.txPlan/TxGov); beim Bildschirmteilen nur l als Kamera
  function hornTuneCam(R, conn) {
    var mine = hornMyRefs(R).concat([hornMyRef(R, conn)]), H = R.horn;
    var others = Object.keys(conn.peers || {}).filter(function (r) { return mine.indexOf(r) < 0; }).length;
    var lv = conn.gov ? conn.gov.level : 0, set = function (e, w) {
      var d = false;
      ['active', 'maxBitrate', 'maxFramerate', 'scaleResolutionDownBy'].forEach(function (k) { if (w[k] !== undefined && e[k] !== w[k]) { e[k] = w[k]; d = true; } });
      return d;
    };
    var hOf = function (t) { try { return t && t.getSettings ? t.getSettings().height || 0 : 0; } catch (e) { return 0; } };
    var wOf = function (t) { try { return t && t.getSettings ? t.getSettings().width || 0 : 0; } catch (e) { return 0; } };
    Object.keys(conn.legs || {}).forEach(function (k) {
      var L = conn.legs[k], s = L.cam && L.cam.sender;
      if (!s || !s.getParameters) return;
      try {
        var p = s.getParameters(), diff = false, rids = (p.encodings || []).map(function (e) { return e.rid; });
        if (!rids.length) return;
        var plan = H.L.txPlan(conn.path, lv, { others: others, share: !!R.screen, h: hOf(R.cam), w: wOf(R.cam), sh: hOf(R.screen),
                                                    sw: wOf(R.screen), rids: rids });
        p.encodings.forEach(function (e) { if (plan.cam[e.rid] && set(e, plan.cam[e.rid])) diff = true; });
        if (diff) s.setParameters(p).catch(function () { /* naechster Versuch beim naechsten peers */ });
        var ss = L.scr && L.scr.sender;
        if (plan.screen && ss && ss.getParameters) {
          var q2 = ss.getParameters();
          if (q2.encodings && q2.encodings.length && set(q2.encodings[0], plan.screen)) ss.setParameters(q2).catch(function () { /* naechstes Mal */ });
        }
      } catch (e) { /* aelterer Browser */ }
    });
  }
  function hornRef(x, conn) { return x.hpn ? x.hpn[conn.node] : x.hp; }
  function hornMyRef(R, conn) { var x = myLeg(R); return (x && hornRef(x, conn)) || (conn.cand && conn.cand.peer) || ''; }
  // Kennung am Knoten -> Geraet: aus der Teilnehmerliste (Kennung je Knoten, hpn), P9/P10 auch Teilnehmende anderer Knoten
  // (Kaskade: sie behalten die Kennung ihres Knotens) - eigene Knoten ueber hpn, Knoten anderer Server ueber die Kennungen,
  // die jedes Geraet im versiegelten Zustand (state.hp) selbst meldet
  function hornDevOf(R, conn, ref) {
    var o = null, H = R.horn;
    if (!ref) return null;
    (R.legs || []).forEach(function (x) {
      if (hornRef(x, conn) === ref) o = x.device;
      else if (!o && x.hpn) Object.keys(x.hpn).forEach(function (k) { if (x.hpn[k] === ref) o = x.device; });
    });
    if (!o && H && H.hpx) Object.keys(H.hpx).forEach(function (d) { if (H.hpx[d].indexOf(ref) >= 0 && legOf(R, d)) o = d; });
    return o;
  }
  // Eigene Kennungen an den Knoten, mit denen das Geraet gerade verbunden ist (state.hp, hoechstens 4)
  function hornMyRefs(R) {
    var out = [];
    hornConns(R).forEach(function (c) { var r = hornMyRef(R, c); if (r && out.indexOf(r) < 0) out.push(r); });
    return out.slice(0, 4);
  }
  function hornConns(R) { var H = R.horn; return [H.cur].concat(H.olds, [H.next, H.side]).filter(function (c) { return c && !c.dead; }); }
  // CSRC -> Geraet je Knoten-Verbindung (CSRCs vergibt jeder Knoten selbst): aus peers (Ereigniskanal, POST /leg) und
  // aus der Belegung der Plaetze; nur Geraete aus der Teilnehmerliste
  function hornMap(R) {
    var H = R.horn; if (!H || !H.X) return;
    var me_ = myDev().id;
    hornConns(R).forEach(function (conn) {
      var cp = {}, m = {};
      Object.keys(conn.peers || {}).forEach(function (ref) { cp[conn.peers[ref] >>> 0] = ref; });
      Object.keys(conn.legs).forEach(function (r) { (conn.legs[r].slots || []).forEach(function (s) { if (s.peer && s.csrc) cp[s.csrc >>> 0] = s.peer; }); });
      Object.keys(cp).forEach(function (k) { var d = hornDevOf(R, conn, cp[k]); if (d && d !== me_) m[k] = d; });
      conn.csrc = m;
      var key = JSON.stringify(m);
      if (key !== conn.csrcKey) { conn.csrcKey = key; H.X.csrcMap(m, conn.key); }
    });
  }
  function hornConnState(R, conn) {
    var H = R.horn; if (!H || !live(R)) return;
    var ls = Object.keys(conn.legs).map(function (k) { return conn.legs[k]; });
    var up = ls.length && ls.every(function (L) { return L.pc.connectionState === 'connected'; });
    var bad = ls.some(function (L) { return L.pc.connectionState === 'failed' || L.pc.connectionState === 'closed'; });
    if (up && !conn.up) conn.up = Date.now();
    if (conn.onUp && (up || bad)) conn.onUp(!!up);
    drawInfo(R);
  }
  // Neue Verbindung uebernehmen (make-before-break): die bisherige laeuft weiter, bis die neue Rahmen liefert und die
  // anderen ebenfalls gewechselt haben (hornMon schliesst sie)
  function hornAdopt(R, conn, why) {
    var H = R.horn, prev = H.cur, now = Date.now();
    if (H.next === conn) H.next = null;
    if (H.side === conn) H.side = null;
    H.cur = conn;
    if (prev && prev !== conn) {
      prev.retired = now; H.olds.push(prev);
      // Bild nur noch ueber die neue Verbindung senden (ein Kodierer statt zwei; das Bild kostet beim Wechsel ohnehin ein
      // Schluesselbild), Ton weiter ueber beide, bis die alte schliesst
      Object.keys(prev.legs).forEach(function (k) { var L = prev.legs[k]; [L.cam, L.scr].forEach(function (x) { if (x) x.sender.replaceTrack(null).catch(function () {}); }); });
    }
    if (!H.sw) H.sw = new H.L.Switcher({ node: conn.node, path: conn.path, now: now });
    else H.sw.moved(now, conn.node, conn.path, why);
    if (prev) H.switches.push({ t: now, from: prev.node, to: conn.node, why: why, path: conn.path, fromPath: prev.path });
    if (prev) diagEv(R, prev.node === conn.node ? 'path' : 'switch', prev.node + '/' + prev.path + '>' + conn.node + '/' + conn.path + ' ' + why);
    if (prev && !H.arT) H.arT = setInterval(function () {   // waehrend des Wechsels: Ton alle 50 ms umhaengen (Aussetzer)
      if (!live(R) || !R.horn || !H.olds.length) { clearInterval(H.arT); H.arT = null; if (live(R) && R.horn) hornAudioRoute(R); return; }
      hornAudioRoute(R);
    }, 50);
    if (H.rc) H.rc.adopted(now);                       // Horn-Fix: Erfolg zaehlt erst mit Daten (hornMon: rx)
    var first = !R.since;
    if (!R.since) R.since = now;                       // eigenes "verbunden" (anyConn); die Dauer zaehlt ab answered (sinceOf)
    backCheck(R);                                      // Bugs-DB 3141: Freizeichen erst aus, wenn jemand anderes da ist
    R.connected = true;
    if (R.ui) { R.ui.st.textContent = ''; R.ui.st.hidden = true; }
    if (toneKind === 'back') { R.backSt = R.waiting ? T('Klopft an …') : T('Klingelt bei den anderen …'); status(R, R.backSt); }
    H.note = '';
    hornAudioEls(R, conn); hornMap(R); hornDraw(R); hornRunes(R);
    hornStateOut(R);                                   // P9/P10: neue Kennung am Knoten an alle (Zuordnung ueber Kaskade)
    if (!H.monT) H.monT = setInterval(function () { hornMon(R); }, HORN_MON);
    if (!H.spkT) hornSpeakers(R);
    drawInfo(R); drawCtl(R);
  }
  // Wechseln. why: lost | draining | better (opt.to) | udp-loss / udp (opt.path, selber Knoten)
  function hornSwitch(R, why, opt) {
    var H = R.horn; opt = opt || {};
    if (!H || !live(R) || H.switching || H.rcT || R.done) return;
    if (why === 'lost') { hornLost(R); return; }
    hornLog(H, H.cur, 'switch ' + why);
    var cur = H.cur, hard = why === 'draining';
    H.switching = true;
    if (hard && cur) H.leaving = { node: cur.node, until: Date.now() + HORN_BAD_MS };   // Leeren ist kein Fehler: nur meiden
    if (why === 'draining') hornNote(R, T('Knoten {node} wird gewartet – wechsle ohne Unterbrechung …', { node: cur ? cur.node : '?' }));
    var p;
    if (opt.path && cur) p = hornFresh(R, cur.cand, []).then(function (c) { return hornConnect(R, c, opt.path); }).then(function (conn) { hornAdopt(R, conn, why); });
    else p = hornCands(R, null, hornAvoid(H)).then(function (list) {
      if (opt.to) list = list.filter(function (c) { return c.node === opt.to; });
      else if (hard && cur) list = H.L.reconnectList(list, cur.node);
      if (!list.length && hard && cur) list = [cur.cand];
      return hornStart(R, list, why);
    });
    p.then(function () { H.switching = false; }, function (e) {
      H.switching = false;
      if (!live(R) || e === null) return;
      if (e && e.message === T('Der Anruf ist schon beendet.')) { remoteEnded(R, {}); return; }
      if (hard) { H.rcKeep = cur ? cur.node : null; hornRetry(R, why, e); }   // sonst bleibt die bisherige Verbindung
    });
  }
  // Horn-Fix: Verbindung zum Knoten verloren - Wiederaufbau, immer ueber einen Knoten (nie direkt). Der verlorene Knoten
  // wird nicht gemieden (oft ist er der einzige); gibt es andere, gehen sie vor. Waehrend des Wiederaufbaus ist der
  // Monitor stumm (H.switching bzw. H.rcT), ein geplanter Versuch wird nie abgebrochen.
  function hornLost(R) {
    var H = R.horn, cur = H.cur;
    H.rc = H.rc || new H.L.Reconnect();
    hornLog(H, cur, 'switch lost');
    H.rcKeep = cur ? cur.node : null;
    if (cur) delete H.bad[cur.node];                   // frischer Start: ein Fehler von vor dem Verlust zaehlt nicht
    H.leaving = null;
    if (cur) (H.tried = H.tried || {})[cur.node] = true;
    hornNote(R, T('Verbindung wird wiederhergestellt …'));
    if (H.rc.lost(Date.now())) hornAttempt(R, 'lost');
    else hornRetry(R, 'lost');                         // Verlust kurz nach dem Wiederaufbau: Fehlversuch, Backoff
  }
  function hornAttempt(R, why) {
    var H = R.horn; if (!H || !live(R) || R.done) return;
    H.switching = true;
    // Bugs-DB 2360: gescheiterte Knoten bleiben gemieden (H.bad, HORN_BAD_MS) - erst dann nennt der Server andere (im
    // foederierten 1:1 den Tunnel-Knoten nur, wenn das Geraet den geteilten meidet). Bleibt so kein Kandidat: neuer
    // Durchgang mit allen Knoten, damit niemand ausgesperrt bleibt (vorher wurde H.bad hier bei jedem Versuch geleert)
    var keep = H.rcKeep, av = hornAvoid(H);
    hornCands(R, null, av).then(function (list) {
      if (list.length || !av.some(function (n) { return hornBad(H, n); }) || !live(R)) return list;
      hornLog(H, null, 'avoid leer: neuer Durchgang');
      H.bad = {};
      return hornCands(R, null, hornAvoid(H));
    }).then(function (list) {
      if (!live(R)) throw null;
      if (keep) list = H.L.reconnectList(list, keep);
      if (!list.length && keep && H.cur && H.cur.node === keep) list = [H.cur.cand];   // hornTry holt frische Token
      return hornStart(R, list, H.cur ? why : why === 'join' ? 'join' : 'retry');
    }).then(function () { H.switching = false; }, function (e) {
      H.switching = false;
      if (!live(R) || e === null) return;
      // Bughunt 3: Anruf inzwischen beendet (404 ended) - nicht bis zu 2 min weiter versuchen
      if (e && (e.message === T('Der Anruf ist schon beendet.') || e.status === 404)) { remoteEnded(R, {}); return; }
      hornErr(H, '', e); hornRetry(R, why, e);
    });
  }
  // Naechsten Versuch planen: Backoff 1/2/4/8/15 s (+-20 %), Retry-After (429) beachten, nach 2 min aufgeben.
  // Ein schon geplanter Versuch bleibt stehen (kein Abbrechen und Neuplanen).
  function hornRetry(R, why, e) {
    var H = R.horn; if (!H || !live(R) || H.rcT || HK.mfaBlocked) return;     // 2777: zweiter Faktor verlangt - kein neuer Versuch
    H.rc = H.rc || new H.L.Reconnect();
    var now = Date.now(), ra = Math.max(H.L.retryAfterMs(e), (H.raUntil || 0) - now, 0);
    // 2157: fetch ohne Antwort (TypeError, kein Status) - das Netz des Geraets fehlt gerade, nicht der Server
    var net = !!(e && e.status == null && e.name === 'TypeError');
    var d = H.rc.fail(now, ra, Math.random(), net);
    if (d.direct && feat('horn_direct1') && R.id) { hornDirect(R, why); return; }   // 30 s ohne Knoten: direkt (Server prueft)
    if (d.direct) d = H.rc.fail(now, ra, Math.random(), net);   // alter Server: kein Direkt-Wechsel
    if (d.giveUp) { fail(R, T('Die Verbindung zum Anruf-Knoten ließ sich nicht wiederherstellen.')); return; }
    // Nr. 119: Notaus bzw. erschoepftes Kontingent beim anderen Server - Wiederholen hilft nicht (Notaus) bzw. selten
    // (Kontingent: hoechstens drei Versuche), statt bis zu 2 min "neuer Versuch" zu zeigen
    if (H.fedErr && (H.fedWhy === 'off' || H.fedWhy === 'local_off' || (H.fedWhy === 'quota' && d.n > 3))) { fail(R, H.fedErr); return; }
    hornNote(R, (H.fedErr ? H.fedErr + ' ' : '') + (H.cur || why === 'lost' ? T('Verbindung wird wiederhergestellt …')
      : T('Kein Knoten erreichbar – neuer Versuch in {s} s …', { s: Math.max(1, Math.round(d.wait / 1000)) })));
    hornLog(H, null, 'retry ' + d.n + (net ? ' netz' : '') + ' in ' + d.wait + 'ms');
    H.rcT = setTimeout(function () { H.rcT = null; hornAttempt(R, why); }, d.wait);
  }
  // Horn-Fix: 30 s ohne Knoten - den Server um den Wechsel auf direkt bitten (er prueft, dass wirklich keiner geht)
  function hornDirect(R, why) {
    var H = R.horn; if (!H || !live(R)) return;
    H.switching = true;
    hornLog(H, null, 'direct?');
    api('POST', '/api/calls/' + R.id + '/direct', { device: myDev().id, avoid: Object.keys(H.tried || {}) }).then(function (r) {
      H.switching = false;
      if (!live(R)) return;
      hornToMesh(R, r.offer_to);
    }, function (e) {
      H.switching = false;
      if (!live(R) || e === null) return;
      if (e && (e.status === 404 || e.message === T('Der Anruf ist schon beendet.'))) { remoteEnded(R, {}); return; }
      var hb = e && e.data && e.data.horn_block;
      if (hb) H.rc.directRefused(hb);
      hornErr(H, '', e); hornRetry(R, why, e);
    });
  }
  // Horn-Fix: Anruf laeuft jetzt direkt (eigene Anfrage oder call.topo) - Knoten-Verbindungen schliessen, Mesh wie im
  // Gruppenanruf: Angebote nur an Endpunkte mit groesserer Geraete-ID (kein Glare), von kleineren kommen sie
  function hornToMesh(R, offerTo) {
    if (!R.horn || R.done) return;
    var pend = R.horn.meshQ || [];                    // vor der Bestaetigung eingegangene Mesh-Signale (hornSig)
    // 2.5 A3 (S11): Signale von Geraeten, die beim Eintreffen noch nicht in der Liste standen (hornSig: H.q), z. B. das
    // Angebot eines gerade beigetretenen Browsers - jetzt mit zustellen
    (R.horn.q || []).forEach(function (d) { if (d && legOf(R, d.from_device) && pend.indexOf(d) < 0) pend.push(d); });
    hornStop(R); R.horn = null;
    if (R.call) R.call.topo = 'mesh';
    R.directNote = T('Anruf-Knoten nicht erreichbar – direkt verbunden');
    HK.toast(R.directNote, null, null, 12000);
    status(R, R.directNote);
    var me_ = myDev().id;
    var list = Array.isArray(offerTo) ? offerTo : (R.legs || []).filter(function (x) { return x.device > me_; }).map(function (x) { return x.device; });
    list.forEach(function (dev) { meshOffer(R, dev); });
    pend.forEach(function (d) { sigRoute(R, d); });
    drawTiles(R); drawCtl(R); drawInfo(R); drawMedia(R);
  }
  function meshOffer(R, dev) {
    var x = legOf(R, dev); if (!x || linkOf(R, dev) || !live(R)) return;
    var L = newLink(R, dev, personOf(x));
    peerKeys(L).then(function () {
      if (!L.peerDevs[dev]) { dropLink(L, T('Unbekanntes Gerät von {name} abgelehnt.', { name: x.name || '?' })); return; }
      L.pc = makePC(L); addLocal(L, L.pc, false);
      return L.pc.createOffer().then(function (o) { return L.pc.setLocalDescription(o); }).then(function () {
        L.n = 1;
        return sendSignal(L, sdpBody(L, 'offer', L.pc.localDescription.sdp, 1));
      }).then(function () {
        flushIce(L);
        L.connT = setTimeout(function () { if (live(L) && !L.connected) iceFailed(L); }, 30000);
      });
    }).catch(function (e) { if (live(L)) dropLink(L, T('Verbindung nicht aufgebaut: {err}', { err: (e && e.message) || '?' })); });
  }
  // Neuzeichnen gebuendelt (Meldungen des Workers kommen je Empfaenger einzeln)
  function hornDrawSoon(R) {
    var H = R.horn; if (!H || H.drawT) return;
    H.drawT = setTimeout(function () { H.drawT = null; if (live(R) && R.horn === H) hornDraw(R); }, 80);
  }
  function hornConnClose(R, conn) {
    if (!conn || conn.dead) return;
    conn.dead = true;
    var H = R.horn;
    // Bughunt W08: kein DELETE, wenn der Knoten das Bein schon beendet hat (closed) oder der Anruf vorbei ist - dann
    // beendet Saga die Beine selbst (kick beim Verlassen, close am Ende); das DELETE kam sonst als 404 hinterher
    var del = !conn.closed && !R.done && !R.ending;
    Object.keys(conn.legs).forEach(function (role) {
      var L = conn.legs[role];
      if (L.ws) { try { L.ws.close(); } catch (e) { /* zu */ } L.ws = null; }
      if (L.id && del) hornFetch(conn.url + '/api/sfu/leg/' + encodeURIComponent(L.id), null, 'DELETE').catch(function () {});
      try { L.pc.close(); } catch (e) { /* zu */ }
      hornTunClose(L);
      if (H) (L.recv || []).forEach(function (x) { delete H.vown[x.rid]; });
    });
    if (conn.fr) { conn.fr.close(); conn.fr = null; }   // 2.5 B2: lokale Schleife, Attrappen, Rahmen-WebSockets
    conn.audios.forEach(function (a) { a.srcObject = null; a.remove(); });
    conn.audios = [];
    if (H && H.X) H.X.csrcDrop(conn.key);
    if (H) { H.olds = H.olds.filter(function (x) { return x !== conn; }); if (H.cur === conn) H.cur = null; if (H.next === conn) H.next = null; if (H.side === conn) H.side = null; }
  }

  // --- Laufende Beobachtung (alle 0,5 s): Verbindung, Wechsel, Ton, Sprecher, Ping, Qualitaet --------------------------
  function hornMon(R) {
    var H = R.horn; if (!H || !live(R) || R.done) { if (H) clearInterval(H.monT); return; }
    var now = Date.now(), cur = H.cur;
    if (cur && !H.switching && !H.rcT) {
      var worst = 'connected';
      Object.keys(cur.legs).forEach(function (k) {
        if (cur.legs[k].pend) return;                  // L3: Ton-Bein wird gerade ersetzt
        var s = cur.legs[k].pc.connectionState;
        if (s === 'failed' || s === 'closed') worst = s; else if (s !== 'connected' && worst === 'connected') worst = 'disconnected';
      });
      var d = H.sw.conn(now, worst);
      if (d) { hornLog(H, cur, 'ice ' + worst); hornSwitch(R, d.why); return; }
    }
    // Neues Bein liefert Rahmen? (RTP-Quellen der Tonplaetze, ersatzweise 1,5 s nach dem Verbinden)
    hornConns(R).forEach(function (c) {
      if (c.rx || !c.up) return;
      var got = Object.keys(c.legs).some(function (k) {
        return (c.legs[k].aud || []).concat(c.legs[k].vid || []).some(function (x) { return x.receiver.getSynchronizationSources && x.receiver.getSynchronizationSources().length; });
      });
      if (got || now - c.up > 1500) {
        c.rx = now;
        if (c === H.cur && H.rc && H.rc.active()) { H.rc.rx(); H.rcKeep = null; H.raUntil = 0; H.tried = {}; hornLog(H, c, 'wieder da'); }
      }
    });
    // Alte Verbindungen schliessen (make-before-break): 2 s nachdem die neue liefert, wenn die alte nichts Eigenes mehr
    // bringt - kein Absender, den man nur dort hoert (der neue Knoten vergibt seine Tonplaetze erst nach ein paar
    // Takten) - und man selbst nicht gerade spricht, waehrend am alten Knoten noch andere zuhoeren. Hoechstens 15 s.
    // Eigenes: ein Absender, dessen Ton dort frisch ankommt (CSRC der Rahmen, nicht die Belegung), mit Pegel (dekodiert,
    // unbekannt = ja), den die neue Verbindung noch nicht stetig (HORN_A_STEADY) liefert.
    var onCur = {}, pnow = performance.now();
    if (H.olds.length && cur && cur.rx) { hornSelfLevel(R, cur); hornRecvLevels(H.olds); onCur = hornLiveOn(cur); }
    H.olds.slice().forEach(function (o) {
      if (!cur || !cur.rx) return;
      // Eigene Bild-Leitung (TCP/TLS-Wege: Ton und Bild getrennt) nach OVERLAP_MIN zu wie bisher die ganze Verbindung -
      // das Bild sendet sie seit der Uebernahme nicht mehr; nur der Ton bleibt fuer die Ueberlappung (spart das Dekodieren
      // der Kacheln doppelt, waehrend die anderen Geraete noch wechseln)
      if (o.legs.video && o.legs.audio && H.L.closeOld(now, Math.max(cur.rx, o.retired || 0), 0)) hornLegClose(R, o, 'video');
      var uniq = '';
      o.audios.forEach(function (a) {
        var x = hornAudioNow(o, a), lv = typeof a._lvl === 'number' && a._lvlOf === x.dev ? a._lvl : 1, c = x.dev && onCur[x.dev];
        if (!uniq && x.dev && !(c && pnow - (c._bad || pnow) >= HORN_A_STEADY) && x.age <= 300 && lv > 0.02) uniq = x.dev.slice(0, 8);
      });
      var mine = hornMyRef(R, o), listeners = Object.keys(o.peers || {}).filter(function (ref) { return ref !== mine; }).length;
      var need = uniq || (listeners > 0 && hornSelfLv(R) > 0.02);
      var dead = Object.keys(o.legs).some(function (k) { var s = o.legs[k].pc.connectionState; return s === 'failed' || s === 'closed'; });
      if (dead || o.closed || H.L.closeOld(now, Math.max(cur.rx, o.retired || 0), need ? 1 : 0)) { hornLog(H, o, 'zu' + (need ? ' (15 s)' : '') + ' uniq=' + uniq + ' hoerer=' + listeners + ' selbst=' + Math.round((H.selfLevel || 0) * 100) / 100); hornConnClose(R, o); hornDraw(R); }
    });
    hornAudioRoute(R);
    if (H.olds.length || H.next) hornDraw(R);           // Wechsel: Kacheln folgen den Rahmen der neuen Verbindung
    if (cur && cur.ws && cur.ws.readyState === 1 && now - (cur.pingAt || 0) >= HORN_PING) {
      cur.pingAt = now; cur.pingN++; cur.pings[cur.pingN] = performance.now(); delete cur.pings[cur.pingN - 10];   // verlorene Pongs nicht sammeln
      try { cur.ws.send(JSON.stringify({ t: 'ping', n: cur.pingN })); } catch (e) { /* zu */ }
    }
    if (cur && now - H.statT >= 3000) { H.statT = now; hornStats(R, cur); }
    // Auf TCP/TLS zu einem Knoten mit UDP: alle 10 s die UDP-Probe (Rueckkehr auf UDP nach 30 s ok, hoechstens 1x je 5 min)
    if (cur && cur.path !== 'udp' && cur.cand.udp && cur.cand.tokens && cur.cand.tokens.both && now - (H.udpProbeAt || 0) >= 10000) {
      H.udpProbeAt = now;
      hornProbe(cur.cand, window.SagaHorn.K.PROBE_MS).then(function (m) { if (live(R) && H.cur === cur) H.meas[cur.node] = m; });
    }
    // Andere Kandidaten (mit Kaskade, P9): alle 30 s frische Liste, messen, Hysterese entscheidet
    // Bugs-DB 2202: unter CPU-Grenze des Kodierers (hornStats setzt cur.cpuAt) keine Wechsel wegen "besser"
    // - nur der Rueckweg auf UDP (2201, back) bleibt erlaubt: der Tunnel-/Rahmen-Weg erzeugt oft selbst die CPU-Last
    var cpuHold = cur && H.L.cpuHold && H.L.cpuHold(cur.cpuAt, Date.now());
    if (cur && !H.switching && !H.rcT && now - (H.candT || cur.created) >= HORN_CANDS_EVERY) {
      H.candT = now;
      hornCands(R, null, []).then(function (list) {
        var others = list.filter(function (c) { return c.node !== cur.node; });
        if (!others.length || !live(R)) return;
        return hornMeasure(R, list).then(function (m) {
          var fd = hornFramesDev(H), cc = cur.cand || {};
          // Bugs-DB 2202: der aktuelle Knoten mit derselben frischen Probe wie die anderen (eigene WS-Pings nur als Rueckfall)
          var curScore = H.L.score({ ok: true, rtts: H.L.curRtts ? H.L.curRtts(m[cur.node], cur.rtts) : (cur.rtts.length ? cur.rtts : (m[cur.node] || {}).rtts), udp: cur.path === 'udp' ? 1 : null },
                                   { here: true, udp: cur.path === 'udp', load: (list.filter(function (c) { return c.node === cur.node; })[0] || {}).load,
                                     tcp: cc.tcp, tls: cc.tls, ws: cc.ws, frames: cc.frames }, true, fd);
          // Bugs-DB 2201: Rueckweg vom Knoten ohne UDP (Tunnel/Rahmen-Weg) zu einem Knoten mit UDP-Antwort (horn.js back)
          var x = H.sw.observe(Date.now(), curScore, others.map(function (c) {
            // 2345: Mindestzahl Pings nur fuer 'besser'; der Rueckweg auf UDP (2201) bleibt wie bisher (unter Last oft duenne Probe)
            var bk = !!(H.L.back && H.L.back(cur.path, cc, c, m[c.node], true));
            return { node: c.node, score: bk ? H.L.score(m[c.node], c, true, fd) : H.L.scoreSure(m[c.node], c, true, fd), back: bk };
          }).filter(function (o) { return !cpuHold || o.back; }));
          if (x) hornSwitch(R, 'better', { to: x.to });
        });
      }).catch(function () {});
    }
  }
  // Pegel des dekodierten Tons je Tonplatz (inbound-rtp audioLevel; audioLevel der RTP-Quelle fehlt hinter der Frame-E2E) -
  // nur waehrend eines Wechsels gebraucht, fuer die alten Verbindungen
  function hornRecvLevels(conns) {
    conns.forEach(function (c) {
      c.audios.forEach(function (a) {
        if (a._lvlT) return;
        var of = a._now ? a._now.dev : null;
        a._lvlT = true;
        a._tr.receiver.getStats().then(function (st) {
          var lv = null; st.forEach(function (x) { if (x.type === 'inbound-rtp' && typeof x.audioLevel === 'number') lv = x.audioLevel; });
          a._lvl = lv; a._lvlOf = of;
        }).catch(function () {}).then(function () { a._lvlT = false; });
      });
    });
  }
  // Eigener Sprechpegel (media-source des Ton-Senders): Wechsel (alte Verbindung offen halten, solange man spricht) und
  // eigene Kachel. Bugs-DB 2458: frueher nur waehrend eines Wechsels gemessen - danach blieb der letzte Wert stehen und die
  // eigene Kachel zeigte dauerhaft "spricht" (bzw. ohne Wechsel nie). Jetzt jeden Takt (hornSpeakers), mit Zeitstempel.
  function hornSelfLevel(R, conn) {
    var H = R.horn, L = conn.aLeg || conn.legs.audio || conn.legs.both;
    if (!L || !L.tr || H.selfT) return;
    H.selfT = true;
    L.tr.sender.getStats().then(function (st) {
      var lv = 0; st.forEach(function (x) { if (x.type === 'media-source' && x.kind === 'audio' && typeof x.audioLevel === 'number') lv = x.audioLevel; });
      H.selfLevel = R.mic ? lv : 0; H.selfAt = Date.now(); H.selfN = (H.selfN || 0) + 1;   // 2472: Zahl der Messungen (Tests)
    }).catch(function () {}).then(function () { H.selfT = false; });
  }
  // 2458: eigener Pegel nur frisch (<= 1,5 s alt) und mit Mikro an, sonst 0
  function hornSelfLv(R) {
    var H = R.horn;
    return H && micOn(R) && H.selfAt && Date.now() - H.selfAt <= 1500 ? (H.selfLevel || 0) : 0;
  }
  // 2458: eigene Kachel "spricht" (Schwelle 0,03, Nachlauf 600 ms wie die anderen Kacheln)
  // Bugs-DB 2459: stumm = sofort aus (Nachlauf nur fuer Sprechpausen, wie die anderen Kacheln und iOS/Android); der alte
  // Zeitpunkt faellt weg, damit der Ring beim Wieder-Einschalten nicht kurz aufleuchtet
  // Bugs-DB 2472: dieselbe Regel fuer den Knoten (S = R.horn) und das Mesh (S = R), SagaMeeting.SelfRing (Vektoren "selfRing")
  function hornSelfSpeaking(R) { return selfRingOn(R, R.horn); }
  function selfRingOn(R, S) {
    if (!S) return false;
    var now = Date.now(), mic = micOn(R);
    if (MT && MT.SelfRing) { if (!S.selfRing) S.selfRing = new MT.SelfRing(); return S.selfRing.update(now, S.selfLevel || 0, S.selfAt || 0, mic); }
    if (!mic) { S.selfOnAt = 0; return false; }      // ohne meeting.js: gleiche Regel
    if (S.selfAt && now - S.selfAt <= 1500 && (S.selfLevel || 0) > 0.03) S.selfOnAt = now;
    return !!S.selfOnAt && now - S.selfOnAt < 600;
  }
  // Qualitaet (RTT, Verlust, Einfrieren) und UDP-Regeln aus getStats
  function hornStats(R, conn) {
    var H = R.horn, legs = Object.keys(conn.legs).map(function (k) { return conn.legs[k]; });
    Promise.all(legs.map(function (L) { return L.pc.getStats().catch(function () { return null; }); })).then(function (all) {
      if (!live(R) || conn.dead) return;
      var rtt = null, lost = 0, recv = 0, fz = 0;
      all.forEach(function (st) {
        if (!st) return;
        st.forEach(function (s) {
          if (s.type === 'candidate-pair' && s.nominated && s.state === 'succeeded' && typeof s.currentRoundTripTime === 'number') rtt = Math.max(rtt || 0, s.currentRoundTripTime * 1000);
          if (s.type === 'inbound-rtp') { lost += s.packetsLost || 0; recv += s.packetsReceived || 0; if (s.kind === 'video') fz += s.freezeCount || 0; }
          if (s.type === 'outbound-rtp' && s.qualityLimitationReason === 'cpu') conn.cpuAt = Date.now();   // Bugs-DB 2202
        });
      });
      var now = Date.now(), p = conn.q5 || { lost: lost, recv: recv, fz: fz, t: now };
      var dl = lost - p.lost, dr = recv - p.recv, loss = dl + dr > 0 ? Math.max(0, dl) / (dl + dr) : 0;   // 3 s: UDP-Regel unten
      conn.q5 = { lost: lost, recv: recv, fz: fz, t: now };
      if (rtt == null && conn.rtts.length) rtt = H.L.median(conn.rtts);
      // Analyse 1.11.: Anzeige ueber 30 s (bzw. die bisherige Dauer) mit Hysterese - ein einzelner Freeze im 3-s-Fenster
      // waren 20/min und damit sofort Rot; Schwellen unveraendert (SagaHorn.quality)
      if (!conn.qw) conn.qw = new H.L.QualityWin(30000);
      var q0 = conn.q;
      conn.q = conn.qw.add(now, { rtt: rtt, lost: Math.max(0, dl), recv: Math.max(0, dr), fz: Math.max(0, fz - p.fz), dt: now - p.t });
      conn.net = conn.qw.net || { rtt: rtt == null ? null : Math.round(rtt), loss: 0, freezes: 0 };
      if (conn === H.cur) {
        diagMeta(R, 'horn', conn.path === 'turn' ? 'tls' : conn.path === 'udp' || conn.path === 'tcp' || conn.path === 'ws' ? conn.path : '?', conn.node);
        if (q0 && q0 !== conn.q) diagEv(R, 'quality', q0 + '>' + conn.q + ' rtt=' + conn.net.rtt + ' loss=' + conn.net.loss + ' fz/min=' + conn.net.freezes + ' win=' + conn.net.win + 's');
        all.forEach(function (st, i) { diagRep(R, st, 'v' + legs[i].role[0]); });   // Bein a/v/b: Stats-IDs gelten je PeerConnection
      }
      // A1: Senderate auf TCP/TLS nach der RTT der Bild-Leitung (dort staut sich der Bildstrom; Ton laeuft getrennt)
      if (conn.path !== 'udp') {
        if (!conn.gov) conn.gov = new H.L.TxGov(conn.path);
        var vi = legs.indexOf(conn.legs.video), vr = null;
        if (vi >= 0 && all[vi]) all[vi].forEach(function (s) { if (s.type === 'candidate-pair' && s.nominated && s.state === 'succeeded' && typeof s.currentRoundTripTime === 'number') vr = s.currentRoundTripTime * 1000; });
        var tx = conn.gov.add(now, vr != null ? vr : rtt);
        if (tx) {
          if (conn === H.cur) diagEv(R, 'tx', 'L' + tx.from + '>L' + tx.to + ' rtt=' + tx.rtt + ' base=' + tx.base + ' ' + conn.path);
          hornTuneCam(R, conn);
        }
      }
      if (conn === H.cur && !H.switching && !H.rcT) {
        var udpOk = conn.path !== 'udp' && conn.cand.udp && (H.meas[conn.node] || {}).udp != null;
        var x = H.sw.udp(Date.now(), loss, udpOk);
        if (x && x.path === 'tcp' && conn.cand.tcp === false) x.path = H.L.streamPath(conn.cand, !!hornTunnel() || hornFrames(H, conn.cand));   // 2.5: ohne ICE-TCP -> Tunnel (A3 Huelle, B2 Browser) bzw. TLS
        if (x && x.path !== conn.path && (x.path !== 'udp' || conn.cand.tokens)) hornSwitch(R, x.why, { path: x.path });
      }
      drawInfo(R);
    });
  }
  // Tonplaetze je Verbindung: eigenes <audio> je Platz. Waehrend eines Wechsels spielt je Absender nur EINE Verbindung:
  // die neue, sobald sie Rahmen liefert und der Absender dort einen Tonplatz hat, sonst die alte (keine Luecke, kein Doppel)
  function hornAudioEls(R, conn) {
    var a, H = R.horn;
    Object.keys(conn.legs).forEach(function (k) {
      (conn.legs[k].aud || []).forEach(function (tr, i) {
        if (conn.audios.some(function (x) { return x._tr === tr; })) return;
        a = el('audio', 'cl-raudio'); a.autoplay = true; a.dataset.slot = String(i); a.dataset.conn = conn.key; a._tr = tr; a._i = i;
        if (R.ui) R.ui.w.appendChild(a);
        if (R.sinkId && a.setSinkId) a.setSinkId(R.sinkId).catch(function () {});
        a.srcObject = new MediaStream([tr.receiver.track]); a.muted = !R.spkOut;
        var p = a.play(); if (p && p.catch) p.catch(function (e) { R.audioBlocked = true; diagPlay(R, 'neu', e); drawInfo(R); });
        conn.audios.push(a); conn.aLeg = conn.legs[k];
      });
    });
    if (H) hornAudioRoute(R);
  }
  function hornAudioOwner(conn, i) {
    var L = conn.aLeg, s = L && (L.slots || []).filter(function (x) { return x.class === 'audio'; })[i];
    return s && s.csrc ? conn.csrc[s.csrc >>> 0] || null : null;
  }
  // Alter einer RTP-Quelle in ms. timestamp ist laut Spezifikation timeOrigin + now (Epoch-Zeit, so liefert es Chromium);
  // aeltere Umsetzungen nahmen performance.now(). Ohne Zeitstempel: 0 (frisch).
  function rtpAge(ts) {
    if (!ts) return 0;
    var pn = performance.now();
    return ts > 1e11 ? (performance.timeOrigin || Date.now() - pn) + pn - ts : pn - ts;
  }
  // Wer ist gerade wirklich auf diesem Tonplatz, und wie alt ist sein letzter Rahmen? Absender aus der CSRC der zuletzt
  // gespielten Rahmen (getContributingSources): die Belegung (slots) nennt beim Umbelegen am Knoten den neuen Absender
  // schon, waehrend noch der alte Ton kommt. Ohne CSRC (Browser, lokale Schleife B2): Absender laut Belegung.
  function hornAudioNow(conn, a) {
    var r = a._tr.receiver, src = r.getSynchronizationSources ? r.getSynchronizationSources()[0] : null;
    var cs = r.getContributingSources ? r.getContributingSources() : [], b = null;
    cs.forEach(function (x) { if (!b || (x.timestamp || 0) > (b.timestamp || 0)) b = x; });
    if (b) return { dev: conn.csrc[b.source >>> 0] || null, age: rtpAge(b.timestamp) };
    return { dev: hornAudioOwner(conn, a._i), age: src ? rtpAge(src.timestamp) : Infinity };
  }
  // Wechsel (make-before-break): je Absender spielt genau EIN Tonplatz. Live ist ein Absender auf einem Platz, wenn sein
  // Ton dort seit HORN_A_LIVE ms ohne Aussetzer (> HORN_A_STALL ms ohne Rahmen) ankommt, stetig nach HORN_A_STEADY ms ohne
  // Stocken (> HORN_A_FRESH ms). Die neue Verbindung uebernimmt einen Absender, wenn sie ihn stetig liefert oder die alte
  // stockt; die alte schliesst, wenn die neue jeden dort hoerbaren Absender stetig liefert.
  var HORN_A_LIVE = 1000, HORN_A_STALL = 250, HORN_A_FRESH = 150, HORN_A_STEADY = 3000;
  function hornAudioLive(conn, a) {
    var x = hornAudioNow(conn, a), pnow = performance.now();
    a._now = x;
    if (!x.dev || x.age > HORN_A_STALL) { a._since = 0; a._bad = pnow; a._owner = x.dev; return null; }
    if (a._owner !== x.dev) { a._owner = x.dev; a._since = pnow; a._bad = pnow; }
    if (!a._since) a._since = pnow;
    if (x.age > HORN_A_FRESH) a._bad = pnow;
    return pnow - a._since >= HORN_A_LIVE ? x.dev : null;
  }
  // Absender -> Tonplatz (<audio>) der Verbindung, der ihn nachweislich liefert (hornAudioLive)
  function hornLiveOn(conn) {
    var out = {};
    if (conn) conn.audios.forEach(function (a) { var d = hornAudioLive(conn, a); if (d && !out[d]) out[d] = a; });
    return out;
  }
  function hornAudioRoute(R) {
    var H = R.horn, cur = H.cur, onCur = hornLiveOn(cur), conns = hornConns(R), pick = {}, pnow = performance.now();
    // Je Absender ein Platz: neu und stetig (0) > zuletzt gewaehlt und frisch (0,5) > alt frisch (1) > neu live (1,5) >
    // neu frisch (2) > neu (3) > alt (4); die uebrigen Plaetze mit demselben Absender stumm. Die alte Verbindung hat den
    // tieferen Jitter-Puffer und spielt, bis die neue stetig liefert - der Aufbau der anderen Geraete laesst die neue
    // anfangs oefter stocken. Ohne bekannten Absender: nicht stumm (nichts Doppeltes).
    conns.forEach(function (c) {
      c.audios.forEach(function (a) {
        if (c !== cur) hornAudioLive(c, a);            // a._now auffrischen
        var x = a._now || { dev: null, age: Infinity }, d = x.dev, lc = d && onCur[d];
        a.dataset.owner = d && x.age <= HORN_A_STALL ? d.slice(0, 8) : '';   // Diagnose (Tests): wer gerade wirklich kommt
        if (!d) return;
        var fresh = x.age <= HORN_A_FRESH, rank;
        if (lc && lc !== a && c === cur) rank = 9;
        else if (lc === a) rank = pnow - (a._bad || pnow) >= HORN_A_STEADY ? 0 : 1.5;
        else rank = fresh ? (c === cur ? 2 : 1) : (c === cur ? 3 : 4);
        if (rank > 0 && a._sel && fresh) rank = 0.5;
        if (!pick[d] || rank < pick[d].rank) pick[d] = { a: a, rank: rank };
      });
    });
    conns.forEach(function (c) {
      c.audios.forEach(function (a) {
        var d = a._now && a._now.dev;
        a._sel = !!(d && pick[d] && pick[d].a === a);
        var m = !R.spkOut || !!(d && !a._sel);
        if (a.muted !== m) a.muted = m;
        if (!m && a.paused) a.play().catch(function (e) { diagPlay(R, 'platz', e); });
      });
    });
    return onCur;
  }
  function hornSpk(R) { if (R.horn) hornAudioRoute(R); }
  function hornCam(R) {
    if (!R.horn) return;
    hornConns(R).forEach(function (c) {
      Object.keys(c.legs).forEach(function (k) { var L = c.legs[k]; if (L.cam) L.cam.sender.replaceTrack(R.cam || null).catch(function () {}); });
      hornTuneCam(R, c);                               // A1: Deckel fuer m (Hoehe) erst mit der Kamera bekannt (Kamera spaeter an)
    });
    hornStateOut(R); hornDraw(R);
  }
  function hornMic(R) {
    if (!R.horn) return;
    var t = hornAudioTrack(R);
    hornConns(R).forEach(function (c) {
      Object.keys(c.legs).forEach(function (k) { var L = c.legs[k]; if (L.tr && L.tr.sender.track !== t) L.tr.sender.replaceTrack(t).catch(function () {}); });
      if (c.fr) c.fr.mic(t);                           // 2.5 B2: Pegel fuer audio-level der Ton-Rahmen
    });
    hornStateOut(R); hornList(R);
  }
  // Bildschirm ueber den Knoten: eigener Sender je Bild-Leitung (Platz "screen" bei den anderen)
  function hornScreen(R) {
    if (!R.horn) return;
    hornConns(R).forEach(function (c) {
      Object.keys(c.legs).forEach(function (k) {
        var L = c.legs[k]; if (!L.scr) return;
        if (R.screen) { try { R.screen.contentHint = 'detail'; } catch (e) { /* aelterer Browser */ } }
        L.scr.sender.replaceTrack(R.screen || null).catch(function () {});
      });
      hornTuneCam(R, c);                               // A1: beim Teilen auf TCP/TLS Kamera nur l, Bildschirm gedeckelt
    });
    hornMic(R);                                        // Systemton (gemischt) bzw. wieder nur das Mikrofon
    hornStateOut(R); hornDraw(R);
  }

  // --- Ansicht: Kacheln bis 25, Last-N, Sprecheransicht, Bildschirm --------------------------------------------------------
  // Quellen je Geraet: Bild aus dem Platz, den ein Knoten ihm gerade gibt (aktuelle Verbindung zuerst), Bildschirm aus dem
  // Bildschirmplatz, Sprecher aus dem Sprecherplatz
  function hornVideoLive(tr) {
    var src = tr.receiver.getSynchronizationSources ? tr.receiver.getSynchronizationSources()[0] : null;
    return !!(src && (!src.timestamp || rtpAge(src.timestamp) < 700));
  }
  function hornSources(R) {
    var H = R.horn, out = { vid: {}, scr: null, spk: null }, cur = H.cur;
    // Waehrend eines Wechsels: Bild aus der neuen Verbindung erst, wenn dort Rahmen ankommen (sonst die alte weiter)
    var conns = hornConns(R).sort(function (a, b) { return (b === cur) - (a === cur); });
    conns.forEach(function (c) {
      Object.keys(c.legs).forEach(function (k) {
        var L = c.legs[k];
        (L.slots || []).forEach(function (s) {
          if (s.class === 'audio' || !s.csrc || s.paused) return;
          var d = c.csrc[s.csrc >>> 0], tr = L.recv[s.i];
          if (!d || !tr) return;
          // Bild: das Geraet, dessen Rahmen der Empfaenger gerade wirklich bekommt (Wechsel am Knoten erst am Schluesselbild)
          var vd = tr.rid && H.vown[tr.rid];
          if (s.class === 'screen') { if (!out.scr && (!vd || vd === d) && (H.st[d] || {}).screen !== false) out.scr = { dev: d, track: tr.receiver.track }; return; }
          if (s.class === 'speaker' && (!out.spk || c === cur)) out.spk = d;
          if (vd) d = vd;
          if (conns.length > 1 && !hornVideoLive(tr)) return;
          if (!out.vid[d]) out.vid[d] = { track: tr.receiver.track, cls: s.class, conn: c };
        });
      });
    });
    return out;
  }
  function hornTileEl(R, x) {
    var box = el('div', 'cl-tile'); box.setAttribute('role', 'listitem'); box.dataset.dev = x.device;
    var v = el('video', 'cl-tv'); v.autoplay = true; v.muted = true; v.playsInline = true; v.setAttribute('playsinline', '');
    var still = el('canvas', 'cl-still'); still.width = 320; still.height = 180; still.setAttribute('aria-hidden', 'true');
    var p = personOf(x);
    var av = HK.avatarImg(el('span', 'cl-av', (p.name || '?').charAt(0).toUpperCase()), x.avatar || null, 56); av.setAttribute('aria-hidden', 'true');
    var lab = el('div', 'cl-tl'), tm = el('span', 'cl-tm'); tm.appendChild(icon('micOff')); lab.appendChild(tm); lab.appendChild(el('b', null, shortName(p.name || '?', 15))); lab.appendChild(el('span', 'cl-td', x.dev_name || ''));
    [v, still, av, lab].forEach(function (y) { box.appendChild(y); });
    box.addEventListener('dblclick', function () { var H = R.horn; if (H) { H.pin = H.pin === x.device ? null : x.device; hornSetView(R, 'speaker'); } });
    v.addEventListener('loadeddata', function () { if (live(R) && R.horn) hornDraw(R); });   // erstes Bild da: zeigen
    return { box: box, v: v, still: still, hasStill: false, track: null };
  }
  // 2.5 (MEETING-SPEC §1, §4): je andere Person ein Geraet fuer die Kachel - das mit Bild (Hauptgeraet zuerst), sonst das
  // Hauptgeraet. Eigene weitere Geraete (Begleitgeraete) erscheinen nie als Kachel.
  function hornPersons(R) {
    var H = R.horn, me_ = bridge() ? myDev().id : '', src = H && H.L ? hornSources(R) : { vid: {} }, by = {}, order = [];
    (R.legs || []).forEach(function (x) {
      if (x.device === me_ || mineLeg(x)) return;
      var w = x.who || x.device;
      if (!by[w]) { by[w] = []; order.push(w); }
      by[w].push(x);
    });
    return order.map(function (w) {
      var L = by[w], cam = function (x) { return !!src.vid[x.device] && ((H && H.st[x.device]) || {}).cam !== false; };
      var pick = L.filter(function (x) { return x.role !== 'companion' && cam(x); })[0] || L.filter(cam)[0]
        || L.filter(function (x) { return x.role !== 'companion'; })[0] || L[0];
      return { who: w, dev: pick.device, devs: L.map(function (x) { return x.device; }), mic: L.some(function (x) { return ((H && H.st[x.device]) || {}).mic !== false && x.role !== 'companion'; }) };
    });
  }
  function hornDraw(R) {
    var H = R.horn; if (!H || !R.ui || R.done || !H.L) return;
    // Anruf begann als Mesh und laeuft jetzt ueber den Knoten: Kacheln und Ton-Halter der Meeting-Ansicht abraeumen
    if (R.meshOn || R.ui.w.classList.contains('meet')) {
      R.meshOn = false; meetClear(R); clearTimeout(R.mtT); R.mtT = null;
      links(R).forEach(function (L) { if (L.tile && L.tile.holder) { L.tile.box.remove(); L.tile = null; } });
    }
    var me_ = myDev().id, src = hornSources(R), devs = [], moving = {}, w_, pers = hornPersons(R);
    ringSet(R);                                        // 2125: Sprechring nur ab 3 Personen
    pers.forEach(function (p) { devs.push(p.dev); });
    devs.forEach(function (d) { if (src.vid[d]) moving[d] = true; });
    H.spk = src.spk || H.spk;
    if (H.spk && devs.indexOf(H.spk) < 0) H.spk = null;
    var lay = H.L.tiles(devs, moving, H.pin && devs.indexOf(H.pin) >= 0 ? H.pin : H.spk, H.view), want = {};
    // Streifen (Sprecheransicht bzw. Bildschirm): oben gross (Sprecher-Kachel bzw. Bildschirm), unten die anderen
    var strip = !!src.scr || (H.view === 'speaker' && lay.list.length > 1), pos = 0;
    var hb = R.ui.hbig;
    if (!hb) { hb = R.ui.hbig = el('div', 'cl-hbig'); R.ui.grid.parentNode.insertBefore(hb, R.ui.grid); }
    lay.list.forEach(function (t) {
      var x = legOf(R, t.dev); if (!x) return;
      want[t.dev] = true;
      var T_ = H.tiles[t.dev];
      if (!T_) T_ = H.tiles[t.dev] = hornTileEl(R, x);
      var s = H.st[t.dev] || {}, vs = src.vid[t.dev], tr = vs ? vs.track : null;
      if (tr !== T_.track) {
        // Platz weg (Last-N) bzw. anderer Platz/Knoten (Wechsel): letztes Bild als Standbild, bis neue Rahmen kommen
        if (T_.track && T_.v.videoWidth && s.cam !== false) {
          try { T_.still.getContext('2d').drawImage(T_.v, 0, 0, T_.still.width, T_.still.height); T_.hasStill = true; } catch (e) { T_.hasStill = false; }
        }
        T_.track = tr; T_.v.srcObject = tr ? new MediaStream([tr]) : null; if (tr) T_.v.play().catch(function () {});
      }
      if (s.cam === false) T_.hasStill = false;
      // Rahmen da (sonst bis zum ersten Bild Standbild bzw. Bild der Person). Nr. 067: erst mit echtem Bild (Breite > 0) -
      // vorher bleibt die Kachel dunkel mit Avatar wie im Mesh statt einer leeren hellen Flaeche
      var frames = !!tr && T_.v.readyState >= 2 && T_.v.videoWidth > 0;
      T_.box.classList.toggle('has-video', frames && s.cam !== false);
      T_.box.classList.toggle('still', !frames && T_.hasStill);
      T_.box.classList.toggle('big', !!t.big);
      T_.box.classList.toggle('muted', s.mic === false);
      T_.box.classList.toggle('peer-screen', !!(src.scr && src.scr.dev === t.dev));
      T_.box.classList.toggle('wait', !H.cur);
      T_.box.classList.toggle('speaking', pers.some(function (p) { return p.dev === t.dev && p.devs.some(function (d) { return !!H.speaking[d]; }); }));
      T_.box.setAttribute('aria-label', (x.name || '?') + (x.dev_name ? ' (' + x.dev_name + ')' : '') + (s.mic === false ? ' – ' + T('stumm') : ''));
      if (strip && t.big && !src.scr) { if (T_.box.parentNode !== hb) hb.appendChild(T_.box); }
      else { if (R.ui.grid.children[pos] !== T_.box) R.ui.grid.insertBefore(T_.box, R.ui.grid.children[pos] || null); pos++; }
    });
    Object.keys(H.tiles).forEach(function (d) { if (!want[d]) { H.tiles[d].v.srcObject = null; H.tiles[d].box.remove(); delete H.tiles[d]; } });
    // 2.5 (ANRUF-UI, MEETING-SPEC §7): ab drei Personen ist das eigene Bild eine normale Kachel (kein schwebendes Bild)
    // Bildschirm gross: das eigene Bild nie ueber dem geteilten Inhalt, sondern als Kachel im Streifen (§7)
    var selfT = pers.length + 1 >= 3 || !!src.scr, mineV = R.cam && R.cam.readyState === 'live' ? R.cam : null;
    if (selfT) {
      var ST = H.self;
      if (!ST) {
        ST = H.self = { box: el('div', 'cl-tile cl-me'), v: el('video', 'cl-tv') };
        ST.box.setAttribute('role', 'listitem'); ST.v.autoplay = true; ST.v.muted = true; ST.v.playsInline = true; ST.v.setAttribute('playsinline', '');
        var sav = HK.avatarImg(el('span', 'cl-av', (meName() || '?').charAt(0).toUpperCase()), null, 56); sav.setAttribute('aria-hidden', 'true');
        var sl = el('div', 'cl-tl'), stm = el('span', 'cl-tm'); stm.appendChild(icon('micOff')); sl.appendChild(stm); sl.appendChild(el('b', null, T('Du')));
        [ST.v, sav, sl].forEach(function (y) { ST.box.appendChild(y); });
      }
      if ((ST.v.srcObject && ST.v.srcObject.getVideoTracks()[0]) !== mineV) { ST.v.srcObject = mineV ? new MediaStream([mineV]) : null; if (mineV) ST.v.play().catch(function () {}); }
      ST.box.classList.toggle('has-video', !!mineV);
      ST.box.classList.toggle('muted', !micOn(R));
      ST.box.classList.toggle('speaking', hornSelfSpeaking(R));     // 2458: frischer eigener Pegel, mit Nachlauf
      ST.box.setAttribute('aria-label', T('Du') + (!micOn(R) ? ' – ' + T('stumm') : ''));
      if (R.ui.grid.children[pos] !== ST.box) R.ui.grid.insertBefore(ST.box, R.ui.grid.children[pos] || null);
      pos++;
    } else if (H.self) { H.self.v.srcObject = null; H.self.box.remove(); H.self = null; }
    w_ = R.ui.w; w_.classList.toggle('horn-self', selfT);    // 2.5: eigenes Bild = Kamera; als Kachel da -> nie zusaetzlich schwebend
    if (lay.more) {
      if (!H.more) H.more = el('div', 'cl-tile cl-more');
      H.more.textContent = '+' + lay.more; H.more.title = T('{n} weitere Teilnehmende', { n: lay.more });
      R.ui.grid.appendChild(H.more);
    } else if (H.more) { H.more.remove(); H.more = null; }
    var n = lay.list.length + (selfT ? 1 : 0) + (lay.more ? 1 : 0), w = R.ui.w, cols = H.L.cols(n, window.innerWidth);
    w.classList.add('mesh', 'horn');
    w.classList.toggle('tiles', n > 0);
    w.classList.toggle('horn-strip', strip);
    w.classList.toggle('horn-scr', !!src.scr);
    R.ui.grid.dataset.n = String(Math.min(n, 6));
    R.ui.grid.dataset.cols = String(cols);
    R.ui.grid.dataset.scroll = !strip && Math.ceil(n / cols) > (window.innerWidth <= 640 ? 4 : 5) ? '1' : '0';
    R.ui.grid.style.setProperty('--cols', String(cols));
    gridCenter(R.ui.grid, strip ? 1 : cols);           // Streifen (flex) ohne Raster
    // Bildschirm gross (eigenes Element), sonst Sprecherbild fuer Bild-im-Bild
    var big = src.scr ? src.scr.track : (H.spk && src.vid[H.spk] ? src.vid[H.spk].track : (devs.length && src.vid[devs[0]] ? src.vid[devs[0]].track : null));
    var hs = R.ui.hs;
    if (!hs) { hs = R.ui.hs = el('video', 'cl-hscreen'); hs.autoplay = true; hs.muted = true; hs.playsInline = true; hs.setAttribute('playsinline', ''); R.ui.grid.parentNode.insertBefore(hs, R.ui.grid); }
    var st = src.scr ? src.scr.track : null;
    if ((hs.srcObject && hs.srcObject.getVideoTracks()[0]) !== st) { hs.srcObject = st ? new MediaStream([st]) : null; if (st) hs.play().catch(function () {}); }
    if ((R.ui.rv.srcObject && R.ui.rv.srcObject.getVideoTracks()[0]) !== big) R.ui.rv.srcObject = big ? new MediaStream([big]) : null;
    hornShare(R, src.scr); idleCheck(R); selfFit(R);
    drawPeer(R); pipBtn(R, !!big); pipDraw(R);
  }
  // Leiste beim Teilen (wie 2.4): eigene (rot, Beenden) bzw. "… teilt den Bildschirm"
  function hornShare(R, scr) {
    var b = R.ui && R.ui.share; if (!b) return;
    b.textContent = ''; b.classList.toggle('me', !!R.screen); b.classList.toggle('cap', !R.screen && !!scr);
    if (R.screen) {
      b.appendChild(el('span', 'cl-share-dot'));
      b.appendChild(el('span', 'cl-share-t', R.mix ? T('Du teilst deinen Bildschirm und den Ton') : T('Du teilst deinen Bildschirm')));
      b.appendChild(btn(T('Teilen beenden'), 'cl-pill cl-share-stop', function () { if (live(R) && R.screen) stopScreen(R); }, T('Teilen beenden')));
      b.hidden = false;
    } else if (scr) {
      // 2.5 (§5.5): Hinweis-Chip unten links mit x (blendet ihn fuer diese Freigabe aus), blendet mit den Leisten aus
      var mt = mtOf(R), key = scr.dev + '@' + (scr.track ? scr.track.id : '');
      if (mt.chipOff[key]) { b.hidden = true; return; }
      var x_ = legOf(R, scr.dev), many = x_ && (R.legs || []).filter(function (y) { return y.who === x_.who; }).length > 1;
      var tx = T('{name} teilt den Bildschirm', { name: hornDevName(R, scr.dev) }) + (many && x_.dev_name ? ' (' + x_.dev_name + ')' : '');
      var sp = el('span', 'cl-share-t', tx); sp.title = tx; b.appendChild(sp);
      b.appendChild(btn(icon('x'), 'cl-mini cl-mchip-x', function () { mt.chipOff[key] = true; b.hidden = true; }, T('Hinweis schließen')));
      b.hidden = false;
    } else b.hidden = true;
  }
  function hornSetView(R, v) {
    var H = R.horn; if (!H) return;
    H.view = v === 'speaker' ? 'speaker' : 'grid';
    if (H.view === 'grid') H.pin = null;
    hornDraw(R); drawCtl(R);
  }
  // Sprechring: Pegel der Tonplaetze (RTP-Quelle bzw. Byte 3 auf dem Rahmen-Weg), Absender per CSRC - 3x je Sekunde
  function hornSpeakers(R) {
    var H = R.horn; clearInterval(H.spkT);
    H.spkT = setInterval(function () {
      if (!live(R) || !R.horn) { clearInterval(H.spkT); return; }
      ringSet(R);                                      // 2125: Ring nur ab 3 Personen (auch 1:1 ueber den Knoten: keiner)
      // 2458: eigener Pegel jeden Takt (frueher nur beim Wechsel). Bugs-DB 2459: nur, wenn ihn jemand braucht - die eigene
      // Kachel (ab 3 Personen) bzw. ein laufender Wechsel (hornTick misst dort ohnehin selbst) -, sonst kein getStats je Takt
      if (H.cur && H.cur.rx && (H.self || H.switching || H.olds.length)) hornSelfLevel(R, H.cur);
      if (H.self) H.self.box.classList.toggle('speaking', hornSelfSpeaking(R));
      // lvSeen (Bug 2126): je Verbindung bzw. Leitung, nicht je Anruf - nach einem Knotenwechsel auf einen Knoten ohne Pegel
      // (Rahmen-Weg ohne ok.level) bzw. eine neue Leitung ohne ok.level zurueck auf den Ring am Sprecherplatz
      var now = Date.now(), lv = {}, seen = false;
      hornConns(R).forEach(function (c) {
        var F = c.fr;
        if (F && F.lvOn) seen = true;                  // Rahmen-Weg: gilt fuer die aktuelle Leitung (ok.level der Ton-Leitung)
        c.audios.forEach(function (a) {
          // 2.5 B2 (Rahmen-Weg): Pegel aus Byte 3 der Ton-Rahmen (horn-frames.js, Absender per CSRC des Rahmens) - die
          // Attrappen-Schleife hat nur den Pegel des stillen Tons; ohne ok.level (aelterer Knoten) bleibt der Sprecherplatz
          if (F) {
            var x = F.lvOn && F.lv[a._i], fd = x && c.csrc[x.csrc];
            if (fd && now - x.at < 1000) lv[fd] = Math.max(lv[fd] || 0, x.v);
            return;
          }
          // Absender per CSRC der zuletzt gespielten Rahmen (hornAudioNow), nicht laut Belegung: beim Umhaengen eines Tonplatzes
          // nennt die Belegung schon den neuen Absender, waehrend noch Ton (und Pegel) des alten kommt
          var d = hornAudioNow(c, a).dev, src = a._tr.receiver.getSynchronizationSources ? a._tr.receiver.getSynchronizationSources()[0] : null;
          // aelter als 1 s = der Platz liefert gerade nichts (rtpAge: Epoch-Zeitstempel)
          if (src && typeof src.audioLevel === 'number') c.lvSeen = true;   // RTP: einmal gesehen gilt fuer diese Verbindung
          if (d && src && typeof src.audioLevel === 'number' && !(src.timestamp && rtpAge(src.timestamp) > 1000)) lv[d] = Math.max(lv[d] || 0, src.audioLevel);
        });
        if (!F && c.lvSeen) seen = true;
      });
      H.lvSeen = seen;
      H.levels = lv;
      if (!H.lvSeen && H.spk) lv[H.spk] = 1;           // Browser ohne Pegel: Sprechring am Sprecherplatz des Knotens
      var ch = false;
      Object.keys(H.tiles).forEach(function (d) {
        var mic = (H.st[d] || {}).mic !== false, on = (lv[d] || 0) > 0.03 && mic;
        if (on) H.speakAt = H.speakAt || {}, H.speakAt[d] = now;
        else if (!mic && H.speakAt) delete H.speakAt[d];   // 2459: stumm = sofort aus, kein Nachlauf (wie iOS/Android)
        var keep = on || (mic && H.speakAt && now - (H.speakAt[d] || 0) < 600);
        if (!!H.speaking[d] !== !!keep) { ch = true; if (keep) H.speaking[d] = true; else delete H.speaking[d]; }
        H.tiles[d].box.classList.toggle('speaking', !!keep);
      });
      // Teilnehmerliste: nur den Sprechring umschalten, nicht neu zeichnen (sonst gehen Klicks auf ihre Knoepfe verloren)
      if (ch && H.plist && R.ui && R.ui.w) R.ui.w.querySelectorAll('.cl-plist .cl-pl[data-dev]').forEach(function (li) { li.classList.toggle('speaking', !!H.speaking[li.dataset.dev]); });
    }, 330);
  }
  // --- Kopfzeile: Verschluesselung, Dauer, Zahl, Weg mit Qualitaetspunkt, Runensiegel --------------------------------------
  // 2.5 (ANRUF-UI): Schloss-Symbol + Text (kein Emoji)
  function lockEl(txt) { var s_ = el('span', 'cl-lock'); s_.appendChild(icon('lock')); s_.appendChild(document.createTextNode(txt)); return s_; }
  // Pseudonym-Handles (~abc…) in der Mitte kuerzen, normale Namen kuerzt das CSS am Ende
  function shortName(n, max) { max = max || 18; n = n || ''; if (n.charAt(0) !== '~' || n.length <= max) return n; var k = Math.floor((max - 1) / 2); return n.slice(0, k) + '…' + n.slice(n.length - (max - 1 - k)); }
  function hornInfo(R) {
    var i = R.ui.info, H = R.horn; i.textContent = '';
    ownChip(R, i);
    // 2.5 (ANRUF-UI): Titel, darunter die Dauer, dann eine Sicherheitszeile
    var hd = el('span', 'cl-head');
    hd.appendChild(el('b', 'cl-title', shortName(R.dm ? ((R.peer && (R.peer.name || R.peer.username)) || R.title) : (R.title || T('Gruppenanruf')), 32)));
    if (R.since) hd.appendChild(el('span', 'cl-dur', durNow(R)));     // Bughunt W09: ab answered (Server), wie im 1:1
    i.appendChild(hd);
    if (!R.dm) {
      // 2.5 (§4.1): Personen zaehlen; die Grenze bleibt geraete-basiert ("11/12 Geraete" erst ab Grenze - 2)
      var nd = (R.legs || []).length || 1, lim = R.limit || 0, np = personCount(R), cnt = el('span', 'cl-count cl-chip');
      cnt.appendChild(icon('users')); cnt.appendChild(document.createTextNode(lim && nd >= lim - 2 ? nd + '/' + lim : String(np)));
      cnt.title = lim && nd >= lim - 2 ? T('{n}/{m} Geräte', { n: nd, m: lim }) : T('{n} {n:Person|Personen}', { n: np }) + ' · ' + T('{n} Geräte', { n: nd });
      cnt.setAttribute('aria-label', cnt.title);
      i.appendChild(cnt);
    }
    i.appendChild(lockEl(T('Ende-zu-Ende verschlüsselt')));
    i.lastChild.title = T('Ton und Bild sind je Rahmen mit dem Schlüssel des sendenden Geräts verschlüsselt (saga-horn/v1). Der Knoten leitet nur weiter und kann nichts entschlüsseln.');
    var cur = H.cur;
    if (cur && H.L) {
      var pn = H.L.pathName(cur.path), q_ = cur.q || 'good', net = cur.net || {};
      var pth = el('span', 'cl-path cl-hpath cl-q cl-q-' + q_, pn);
      var qt = q_ === 'good' ? T('gute Verbindung') : q_ === 'mid' ? T('mittlere Verbindung') : T('schwache Verbindung');
      var port = '443'; try { port = new URL(cur.url).port || '443'; } catch (e) { /* ohne Adresse: Standard */ }   // tatsaechlicher Port des Knotens
      pth.title = T('Weg zum Knoten {node}: {path}', { node: cur.node, path: cur.path === 'udp' ? T('UDP (schnellster Weg)') : cur.path === 'turn' ? T('TLS über Port {port} (Rückfall)', { port: port }) : cur.path === 'ws' ? T('WebSocket über die Saga-Adresse') : T('TCP über Port {port}', { port: port }) })
        + ' · ' + T('Empfangsqualität') + ': ' + qt + (net.win ? ' (' + T('über {s} s', { s: net.win }) + ')' : '')
        + (net.rtt != null ? ' · RTT ' + net.rtt + ' ms' : '') + (net.loss ? ' · ' + T('Verlust {p} %', { p: Math.round(net.loss * 1000) / 10 }) : '')
        + (net.freezes ? ' · ' + T('Standbilder {n}/min', { n: net.freezes }) : '');
      pth.setAttribute('aria-label', pth.title);
      i.appendChild(pth);
      if (H.next || H.olds.length) i.appendChild(el('span', 'cl-path cl-hmove', T('wechselt den Knoten …')));
    }
    if (H.runes) {
      var rb = btn(H.runes.runes, 'cl-runes', function () {
        H.rpop = !H.rpop; rb.setAttribute('aria-expanded', String(H.rpop));
        if (H.rpop && H.plist) { H.plist = false; hornList(R); drawCtl(R); }    // nie zwei Fenster uebereinander (Nr. 071)
        hornRunePop(R);
      }, T('Runensiegel – zum Vergleichen'));
      rb.setAttribute('aria-expanded', String(!!H.rpop)); rb.lang = 'und';
      i.appendChild(rb);
    }
    if (R.ui.un) R.ui.un.hidden = !R.audioBlocked;
  }
  // Runensiegel: 6 Runen aus SHA-256(call_id ‖ sortierte Geraeteschluessel aller aktiven Endpunkte) - aendert sich bei
  // jedem Beitritt und Abgang. Alle sehen dieselben Runen = genau diese Geraete sind im Anruf.
  function hornRunes(R) {
    var H = R.horn; if (!H || !H.X || !R.id) return;
    var me_ = myDev(), devs = (R.legs || []).map(function (x) { return x.device; }).sort();
    Promise.all((R.legs || []).map(function (x) {
      if (x.device === me_.id) return Promise.resolve(me_.sign_pk);
      var P = hornPeer(R, x);
      return peerKeys(P).then(function () { var d = P.peerDevs[x.device]; return d ? d.sign_pk : null; }).catch(function () { return null; });
    })).then(function (pks) {
      var ok = pks.filter(Boolean), key = devs.join(',') + '|' + ok.length;
      if (!live(R) || key === H.runesKey) return;
      H.unverified = (R.legs || []).filter(function (x, i) { return !pks[i]; }).map(function (x) { return x.device; });
      H.runesKey = key;
      return H.X.runes(R.id, ok).then(function (r) { if (live(R)) { H.runes = r; drawInfo(R); hornRunePop(R); hornList(R); } });
    }).catch(function () {});
  }
  function hornRunePop(R) {
    var H = R.horn, w = R.ui && R.ui.w; if (!w) return;
    var p = w.querySelector('.cl-rpop');
    if (!H.rpop || !H.runes) { if (p) p.remove(); return; }
    if (!p) { p = el('div', 'cl-rpop'); p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', T('Runensiegel')); w.appendChild(p); }
    p.textContent = '';
    var hd = el('div', 'cl-rpop-h'); hd.appendChild(el('b', null, T('Runensiegel')));
    hd.appendChild(btn(icon('x'), 'cl-mini', function () { H.rpop = false; hornRunePop(R); drawInfo(R); }, T('Schließen')));
    p.appendChild(hd);
    var big = el('div', 'cl-rpop-r', H.runes.runes); big.lang = 'und'; p.appendChild(big);
    p.appendChild(el('div', 'cl-rpop-n', H.runes.names.join(' · ')));
    p.appendChild(el('p', null, T('Vergleicht die sechs Runen, zum Beispiel durch Vorlesen. Sehen alle dieselben, sind genau die Geräte in der Teilnehmerliste im Anruf – niemand sonst kann mithören, auch nicht der Server oder der Knoten.')));
    p.appendChild(el('p', 'cl-rpop-s', T('Die Runen ändern sich, sobald jemand beitritt oder geht.')));
    if ((H.unverified || []).length) p.appendChild(el('p', 'cl-rpop-w', T('Nicht geprüft: {names}', { names: H.unverified.map(function (d) { return hornDevName(R, d); }).join(', ') })));
  }
  // --- 2.5 (L7): "Nicht dabei" + Erneut klingeln (Gruppenanruf; Anruf-Objekt invites, Ereignis call.invites) -----------
  // Mitglieder ohne Geraet im Anruf mit Zustand; "klingelt" laeuft nach since + ring_s auch ohne Ereignis ab (Server-Uhr
  // ueber now). Klick: sofort "klingelt …" (vorlaeufig), bei Fehler zurueck + Hinweis.
  var INV_ORDER = { ringing: 0, declined: 1, missed: 2, left: 3, none: 4, removed: 5, old: 6 };
  function invIn(R, d) {
    R = roomOf(R);
    if (!Array.isArray(d.invites) || R.kind !== 'group' || (R.call && R.call.dm)) return false;
    var rv = typeof d.rv === 'number' ? d.rv : 0;
    if (R.invRv && rv && rv < R.invRv) return false;  // aelterer Stand (kam nach einem neueren)
    if (rv) R.invRv = rv;
    if (typeof d.now === 'number') R.invSkew = d.now - Date.now() / 1000;
    if (d.ring_s) R.invRing = d.ring_s;
    R.inv = d.invites; R.invMore = d.invites_more || 0;
    invTimer(R);
    return true;
  }
  function invNow(R) { return Date.now() / 1000 + (R.invSkew || 0); }
  function invRingS(R) { return R.invRing || (R.call && R.call.ring_s) || 45; }
  // Zustand je Person: vorlaeufiges Klingeln (Klick) vor dem Stand des Servers, "klingelt" nur innerhalb der Klingeldauer
  function invState(R, x) {
    var p = (R.invPend || {})[x.who], now = invNow(R);
    if (p && p > Date.now()) return 'ringing';
    if (x.state === 'ringing' && x.since && x.since + invRingS(R) <= now) return 'missed';
    return x.state in INV_ORDER ? x.state : 'none';
  }
  function invTimer(R) {
    clearTimeout(R.invT);
    var now = invNow(R), next = Infinity;
    (R.inv || []).forEach(function (x) { if (x.state === 'ringing' && x.since) { var t = x.since + invRingS(R) - now; if (t > 0 && t < next) next = t; } });
    if (next < Infinity) R.invT = setTimeout(function () { if (live(R)) invDraw(R); }, Math.ceil(next * 1000) + 300);
  }
  function invDraw(R) { R = roomOf(R); if (R.horn) hornList(R); else if (R.plist) meetList(R); }
  function invLabel(st) {
    return st === 'ringing' ? T('klingelt …') : st === 'declined' ? T('hat abgelehnt') : st === 'missed' ? T('nicht angenommen')
      : st === 'left' ? T('hat den Anruf verlassen') : st === 'old' ? T('App zu alt') : st === 'removed' ? T('entfernt') : T('noch nicht eingeladen');
  }
  // Fokus ueberlebt das Neuzeichnen der Liste (Tastatur): Knoepfe mit data-k
  function focusKey(p) { var a = document.activeElement; return a && p.contains(a) && a.dataset && a.dataset.k ? a.dataset.k : ''; }
  function focusBack(p, k) {
    if (!k) return;
    var b = [].filter.call(p.querySelectorAll('[data-k]'), function (x) { return x.dataset.k === k; })[0];
    if (b && !b.disabled) b.focus();
    else { var h = p.querySelector('.cl-away-h b, .cl-plist-h b'); if (h) { h.tabIndex = -1; h.dataset.k = 'h'; h.focus(); } }
  }
  function awayList(R, p) {
    R = roomOf(R);
    if (R.kind !== 'group' || (R.call && R.call.dm) || !Array.isArray(R.inv)) return;
    if (!R.inv.length && !R.invMore) return;          // alle Mitglieder sind dabei
    var host = hornHost(R), rows = R.inv.slice().map(function (x) { return { x: x, st: invState(R, x) }; });
    rows.sort(function (a, b) { return INV_ORDER[a.st] - INV_ORDER[b.st]; });
    var box = el('div', 'cl-away'); box.setAttribute('role', 'group');
    var hd = el('div', 'cl-away-h'), n = rows.length + (R.invMore || 0);
    var hb = el('b', null, T('Nicht dabei ({n})', { n: n })); hb.id = 'cl-away-h-' + R.id.slice(0, 8); hb.tabIndex = -1; hb.dataset.k = 'h';
    box.setAttribute('aria-labelledby', hb.id); hd.appendChild(hb);
    var again = rows.filter(function (r) { return r.st === 'missed' || r.st === 'declined' || r.st === 'none'; });
    var full = R.kind === 'group' && addSeats(R).left <= 0;   // Rang 4: voll - Klingeln hilft niemandem (Beitritt ginge nicht)
    if (again.length > 1 && !full) {
      var all = btn(T('Alle erneut klingeln'), 'cl-pill cl-away-all', function () { invRing(R, again.map(function (r) { return r.x; })); },
        T('Alle erneut klingeln ({n})', { n: again.length }));
      all.dataset.k = 'all'; hd.appendChild(all);
    }
    box.appendChild(hd);
    var ul = el('ul', 'cl-plist-l cl-away-l');
    rows.forEach(function (r) {
      var x = r.x, nm = x.name || '?', li = el('li', 'cl-pl cl-pl-away ' + r.st);
      var av = HK.avatarImg(el('span', 'cl-av cl-av-s', nm.charAt(0).toUpperCase()), x.avatar || null, 32); av.setAttribute('aria-hidden', 'true');
      var t = el('div', 'cl-pl-t'); t.appendChild(el('b', null, shortName(nm, 18)));
      var sub = el('span', 'cl-td cl-away-st', invLabel(r.st));
      if (r.st === 'ringing') sub.insertBefore(el('i', 'cl-away-dot'), sub.firstChild);
      t.appendChild(sub);
      li.appendChild(av); li.appendChild(t);
      var show = r.st !== 'ringing' && (r.st !== 'removed' || host);
      if (show) {
        var lab = r.st === 'none' ? T('Klingeln') : T('Erneut klingeln');
        var b = btn(lab, 'cl-pill cl-pl-ring', r.st === 'old' ? null : function () { invRing(R, [x]); },
          r.st === 'old' ? T('{name}: App zu alt – braucht eine neuere Saga-Version', { name: nm })
            : r.st === 'none' ? T('{name} klingeln lassen', { name: nm }) : T('{name} erneut klingeln lassen', { name: nm }));
        b.dataset.k = 'r:' + x.who;
        if (r.st === 'old' || full) { b.disabled = true; b.setAttribute('aria-disabled', 'true'); }
        if (full && r.st !== 'old') b.title = T('Der Anruf ist voll – erst wenn jemand auflegt, kann noch jemand dazukommen.');
        var bw = el('div', 'cl-pl-b'); bw.appendChild(b); li.appendChild(bw);
      }
      ul.appendChild(li);
    });
    box.appendChild(ul);
    if (R.invMore) box.appendChild(el('p', 'cl-td cl-away-more', T('und {n} weitere', { n: R.invMore })));
    p.appendChild(box);
  }
  function invRing(R, xs) {
    R = roomOf(R);
    if (!xs.length || R.done) return;
    var until = Date.now() + 15000, who = xs.map(function (x) { return x.who; });
    var fk = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.k : '';
    R.invPend = R.invPend || {};
    who.forEach(function (u) { R.invPend[u] = until; });
    invDraw(R);
    var undo = function () {
      who.forEach(function (u) { if (R.invPend[u] === until) delete R.invPend[u]; });
      invDraw(R);
      var a = document.activeElement, p = R.ui && R.ui.w.querySelector('.cl-plist');   // Tastatur: zurueck auf den Knopf
      if (fk && p && (!a || a === document.body || p.contains(a))) focusBack(p, fk);
    };
    api('POST', '/api/calls/' + R.id + '/invite', { uids: who }).then(function (d) {
      who.forEach(function (u) { if (R.invPend[u] === until) delete R.invPend[u]; });
      if (live(R) && invIn(R, d)) invDraw(R);
      else invDraw(R);
      HK.toast(xs.length === 1 ? T('{name} wird angerufen …', { name: xs[0].name || '?' }) : T('{n} Personen werden angerufen …', { n: xs.length }));
    }).catch(function (e) {
      undo();
      HK.toast(e.status === 429 ? T('Gerade zu oft geklingelt – bitte etwa eine Minute warten.') : (e.message || T('Klingeln hat nicht geklappt.')), null, null, 6000);
    });
  }
  // --- 2.5 (L8): Person hinzufuegen (Gruppenanruf, Anruf-Objekt can_add, POST /api/calls/{id}/add) ---------------------
  // Eigenes Feld ueber der Teilnehmerliste (die Liste zeichnet sich beim Sprechen oft neu - Eingabe und Fokus bleiben so
  // erhalten). Auswahl aus Kontakten bzw. Personensuche wie in der Gruppeninfo; Mitglieder klingeln, andere werden
  // Mitglied des Chats und klingeln. Seiten-Chat: Rueckfrage "<Name> bekommt Zugriff auf die Seite" (409 page_confirm).
  function addOk(R) {
    R = roomOf(R);
    if (R.kind === 'group' && R.call && R.call.dm) return moveOk(R);   // 2.5 (L9): 1:1 -> Konferenz
    return R.kind === 'group' && !(R.call && R.call.dm) && !!(R.call && R.call.can_add) && !!(cfg && (cfg.features || []).indexOf('call_add') >= 0);
  }
  // 2.5 (L9): im 1:1 ueber Knoten (Raum, dm) zieht "Person hinzufuegen" in eine neue Gruppe um. Das Anruf-Objekt kann noch
  // vom Klingeln stammen (move_block ringing) - der Server prueft beim Hinzufuegen frisch und antwortet mit einem Text
  function moveOk(R) {
    var k = R.call || {};
    return feat('call_move') && !!k.dm && (k.can_move === true || k.move_block === 'ringing');
  }
  // Anruf ist in einen neuen Gruppen-Chat umgezogen (Antwort von /add oder call.move): gleiche Verbindungen, neuer Chat
  function moveIn(R, from, nid, k) {
    R = roomOf(R);
    if (R.done || !nid) return;
    var go = function (k) {
      if (!live(R) || R.movedTo === nid) return;
      R.movedTo = nid; R.dm = false; R.chat_id = nid; R.kind = 'group';
      if (k && k.id === R.id) R.call = k;
      else if (R.call) { R.call = Object.assign({}, R.call, { chat_id: nid }); delete R.call.dm; }
      if (R.call && Array.isArray(R.call.invites)) invIn(R, R.call);
      R.title = (R.call && R.call.from && R.call.from.chat) || titleOf(nid) || '';
      if (R.horn && !mtOf(R).force) R.horn.view = hornView();
      var br = bridge(); if (br && br.moved) br.moved(from, nid);
      HK.toast(T('Neue Gruppe – der Anruf läuft dort ohne Unterbrechung weiter.'), null, null, 5000);
      drawInfo(R); drawCtl(R); drawTiles(R); if (R.horn) hornList(R); else meetList(R);
      [1500, 4000].forEach(function (ms) {           // Name der neuen Gruppe aus der Chatliste, sobald sie geladen ist
        setTimeout(function () { if (live(R) && R.chat_id === nid && !R.title) { R.title = titleOf(nid); if (R.title) drawInfo(R); } }, ms);
      });
    };
    if (k) go(k);
    else api('GET', '/api/calls/' + R.id).then(function (r) { go(r.call); }, function () { go(null); });
  }
  function addSeats(R) {
    R = roomOf(R);
    var lim = (R.call && R.call.limit) || 0, used = (R.legs || []).length;
    return { used: used, limit: lim, left: lim ? Math.max(0, lim - used) : 99 };
  }
  function addHead(R, hd) {
    if (!addOk(R)) return;
    var b = btn(icon('userPlus'), 'cl-mini cl-add-go', function () { addOpen(R); }, T('Person hinzufügen'));
    b.dataset.k = 'add'; hd.appendChild(b);
  }
  function addClose(R, back) {
    R = roomOf(R);
    clearTimeout(R.addT);
    if (R.addEl) { R.addEl.remove(); R.addEl = null; }
    if (back) { var g = R.ui && R.ui.w.querySelector('.cl-plist .cl-add-go'); if (g) g.focus(); }
  }
  function addOpen(R) {
    R = roomOf(R); var w = R.ui && R.ui.w; if (!w || !addOk(R)) return;
    addClose(R);
    var p = el('div', 'cl-plist cl-addp'); p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', T('Person hinzufügen'));
    var hd = el('div', 'cl-plist-h'); hd.appendChild(el('b', null, T('Person hinzufügen')));
    hd.appendChild(btn(icon('x'), 'cl-mini', function () { addClose(R, true); }, T('Schließen')));
    p.appendChild(hd);
    var hint = el('p', 'cl-td cl-add-hint'); hint.setAttribute('aria-live', 'polite'); p.appendChild(hint);
    var inp = el('input', 'cl-add-q'); inp.type = 'search'; inp.placeholder = T('Name suchen'); inp.setAttribute('aria-label', T('Person suchen'));
    inp.autocomplete = 'off'; p.appendChild(inp);
    var ul = el('ul', 'cl-plist-l cl-add-l'); p.appendChild(ul);
    p.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); addClose(R, true); } });
    R.addEl = p; w.appendChild(p);
    var draw = function (items, head) {
      ul.textContent = '';
      var st = addSeats(R);
      hint.textContent = st.left <= 0 ? T('Der Anruf ist voll – erst wenn jemand auflegt, kann noch jemand dazukommen.')
        : R.call && R.call.dm ? T('Es entsteht eine neue Gruppe mit euch beiden – der Anruf läuft ohne Unterbrechung weiter.')
        : R.call && R.call.add_page ? T('Hinzufügen teilt die Seite „{title}“ (Lesen).', { title: R.call.add_page })
        : T('Mitglieder klingeln, andere Personen kommen dazu und klingeln dann.');
      // wer schon im Anruf ist, fehlt; Mitglieder ohne Geraet im Anruf: "klingelt erneut" (ref bzw. Handle wie im Roster)
      var inCall = {}, away = {};
      (R.legs || []).forEach(function (x) { inCall[x.ref || x.handle || x.who] = 1; });
      (R.inv || []).forEach(function (x) { away[x.ref || x.handle || x.who] = 1; });
      items = items.filter(function (u) { return !inCall[u.ref]; });
      if (head && items.length) ul.appendChild(el('li', 'cl-add-h', head));
      if (!items.length) { ul.appendChild(el('li', 'cl-td cl-add-none', inp.value.trim() ? T('Niemand gefunden.') : T('Noch keine Kontakte – suche nach einem Namen.'))); return; }
      items.forEach(function (u) {
        if (away[u.ref]) u = Object.assign({}, u, { sub: T('im Chat – klingelt erneut') });
        var li = el('li'), b = el('button', 'cl-pl cl-add-p'); b.type = 'button';
        var av = HK.avatarImg(el('span', 'cl-av cl-av-s', (u.name || '?').charAt(0).toUpperCase()), u.avatar || null, 32); av.setAttribute('aria-hidden', 'true');
        var t = el('span', 'cl-pl-t'); t.appendChild(el('b', null, shortName(u.name || '?', 22)));
        if (u.sub) t.appendChild(el('span', 'cl-td', u.sub));
        b.appendChild(av); b.appendChild(t);
        b.setAttribute('aria-label', T('{name} hinzufügen und anrufen', { name: u.name || '?' }));
        if (st.left <= 0 || u.gone) b.disabled = true;
        b.addEventListener('click', function () { addPick(R, u, false, b); });
        li.appendChild(b); ul.appendChild(li);
      });
    };
    var contacts = function () {
      api('GET', '/api/chat/contacts?limit=30').then(function (r) {
        if (R.addEl !== p || inp.value.trim()) return;
        draw((r.contacts || []).map(function (k) {
          return { ref: k.ref, name: k.name, avatar: k.avatar, gone: !!k.gone, sub: k.remote ? T('Person auf {host}', { host: k.host || k.sub || '' }) : (k.sub || '') };
        }), T('Kontakte'));
      }).catch(function () { if (R.addEl === p) draw([], ''); });
    };
    inp.addEventListener('input', function () {
      clearTimeout(R.addT);
      R.addT = setTimeout(function () {
        var v = inp.value.trim();
        if (!v) { contacts(); return; }
        api('GET', '/api/chat/people?q=' + q(v)).then(function (r) {
          if (R.addEl !== p || inp.value.trim() !== v) return;
          draw((r.users || []).map(function (u) { return { ref: u.username, name: u.name, sub: u.sub, avatar: u.avatar }; })
            .concat((r.remote || []).map(function (u) { return { ref: u.handle, name: u.label || u.name, avatar: u.avatar, sub: T('Person auf {host}', { host: u.host }) }; })), '');
        }).catch(function () {});
      }, 250);
    });
    draw([], ''); contacts();
    inp.focus();
  }
  function addPick(R, u, confirm, b) {
    R = roomOf(R);
    if (R.done || (b && b.disabled)) return;
    var body = { uids: [u.ref] }, nm = u.name || '?';
    if (confirm) body.confirm_page = true;
    if (b) { b.disabled = true; b.classList.add('busy'); }
    var again = function () { if (b) { b.disabled = false; b.classList.remove('busy'); } };
    api('POST', '/api/calls/' + R.id + '/add', body).then(function (d) {
      again();
      if (d.moved && live(R)) moveIn(R, d.moved.from_chat, d.moved.chat_id, d.call);   // 2.5 (L9): 1:1 -> neue Gruppe
      if (live(R) && invIn(R, d)) invDraw(R);
      var f = (d.failed || [])[0];
      if (f) HK.toast(f.error, null, null, 6000);
      else if ((d.pending || []).length) HK.toast(T('{name} kommt dazu, sobald der andere Server zugestimmt hat – danach unter „Nicht dabei“ klingeln lassen.', { name: nm }), null, null, 6000);
      else if ((d.request || []).length) HK.toast(T('{name} ist eingeladen – es klingelt, sobald die Einladung in den Chat angenommen ist.', { name: nm }), null, null, 6000);
      else if (!d.n) HK.toast(T('{name} ist schon im Anruf oder klingelt gerade.', { name: nm }));
      else HK.toast(T('{name} wird angerufen …', { name: nm }));
      if ((d.added || []).length) { var br = bridge(); if (br && br.added && R.call) br.added(R.call.chat_id); }
      if (R.addEl) { var i = R.addEl.querySelector('.cl-add-q'); if (i) { if (i.value) { i.value = ''; i.dispatchEvent(new Event('input')); } i.focus(); } }
    }).catch(function (e) {
      again();
      if (e.status === 409 && e.data && e.data.page_confirm && !confirm) {
        return addAsk(e.data.error).then(function (y) { if (y) addPick(R, u, true, b); else if (b && document.contains(b)) b.focus(); });
      }
      HK.toast(e.status === 429 ? T('Gerade zu oft geklingelt – bitte etwa eine Minute warten.') : (e.message || T('Hinzufügen hat nicht geklappt.')), null, null, 6000);
    });
  }
  // Rueckfrage im Seiten-Chat - wie der Hinweis vor dem Start (cl-hint-page) ueber dem Anruffenster (HK.ask liegt darunter)
  function addAsk(text) {
    return new Promise(function (ok) {
      var back = el('div', 'cl-hint-back'), box = el('div', 'cl-hint cl-hint-page cl-add-ask'); box.setAttribute('role', 'alertdialog'); box.setAttribute('aria-modal', 'true');
      var h = el('b', null, T('Seite teilen?')); h.id = 'cl-add-ask-h'; box.setAttribute('aria-labelledby', h.id); box.appendChild(h);
      var p = el('p', null, text); p.id = 'cl-add-ask-d'; box.setAttribute('aria-describedby', p.id); box.appendChild(p);
      box.appendChild(el('p', 'cl-hint-s', T('Die Seite wird dafür mit Leserecht geteilt.')));
      var row = el('div', 'cl-hint-b'), done = function (v) { box.remove(); back.remove(); ok(v); };
      var no = btn(T('Abbrechen'), 'cl-pill cl-hint-no', function () { done(false); }), go = btn(T('Teilen und anrufen'), 'cl-pill cl-hint-go', function () { done(true); });
      row.appendChild(no); row.appendChild(go); box.appendChild(row);
      back.addEventListener('click', function () { done(false); });
      box.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(false); }
        else if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === no ? go : no).focus(); }
      });
      document.body.appendChild(back); document.body.appendChild(box);
      go.focus({ preventScroll: true });
    });
  }
  // --- Teilnehmerliste (Gastgeber: Stummschalten, Entfernen) ------------------------------------------------------------
  // Seitenleiste fuer die Teilnehmerliste ab 900 px - nicht quer (Hoehe <= 500): dort steht die Leiste rechts senkrecht und die
  // Liste ist ein Blatt links daneben (calls.css, Bugs-DB 2196)
  function plistSide(w) {
    var quer = !!(window.matchMedia && window.matchMedia('(max-height:500px) and (orientation:landscape)').matches);
    return (w.clientWidth || window.innerWidth) >= 900 && !w.classList.contains('small') && !quer;
  }
  function hornHost(R) { return !!(R.call && (R.call.host || (R.call.peer && R.call.peer.username === meName()))); }
  function hornList(R) {
    var H = R.horn, w = R.ui && R.ui.w; if (!H || !w) return;
    var p = w.querySelector('.cl-plist');
    if (!H.plist) { if (p) p.remove(); addClose(R); return; }
    if (!p) { p = el('div', 'cl-plist'); p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', T('Teilnehmende')); w.appendChild(p); }
    var fk = focusKey(p);
    p.textContent = '';
    var legs = R.legs || [], me_ = myDev().id, host = hornHost(R);
    var hd = el('div', 'cl-plist-h'); hd.appendChild(el('b', null, T('Teilnehmende ({n})', { n: legs.length })));
    addHead(R, hd);
    hd.appendChild(btn(icon('x'), 'cl-mini', function () { H.plist = false; addClose(R); hornList(R); drawCtl(R); }, T('Schließen')));
    p.appendChild(hd);
    var ul = el('ul', 'cl-plist-l');
    legs.forEach(function (x) {
      var li = el('li', 'cl-pl' + (H.speaking[x.device] ? ' speaking' : '')); li.dataset.dev = x.device;
      var mine = x.device === me_, s = mine ? { mic: micOn(R) } : (H.st[x.device] || {});
      var av = HK.avatarImg(el('span', 'cl-av cl-av-s', (x.name || '?').charAt(0).toUpperCase()), x.avatar || null, 32); av.setAttribute('aria-hidden', 'true');
      var t = el('div', 'cl-pl-t');
      t.appendChild(el('b', null, shortName(x.name || '?', 15) + (mine ? ' (' + T('du') + ')' : '')));
      var sub = [x.dev_name || '', x.role === 'companion' ? T('Begleitgerät') : '', R.call && R.call.peer && x.who === R.call.peer.username ? T('Gastgeber') : '']
        .filter(Boolean).join(' · ');
      if (sub) t.appendChild(el('span', 'cl-td', sub));
      if ((H.unverified || []).indexOf(x.device) >= 0) t.appendChild(el('span', 'cl-pl-w', T('nicht geprüft')));
      li.appendChild(av); li.appendChild(t);
      li.appendChild(el('span', 'cl-pl-m' + (s.mic === false ? ' off' : ''))); if (s.mic === false) li.lastChild.appendChild(icon('micOff'));
      if (s.mic === false) li.lastChild.title = T('stumm');
      if (host && !mine && x.who !== meName()) {
        var b = el('div', 'cl-pl-b');
        if (s.mic !== false) b.appendChild(btn(T('Stummschalten'), 'cl-pill cl-pl-mute', function () { hornMod(R, x, 'mute'); }, T('{name} stummschalten', { name: x.name || '?' })));
        // Entfernen in zwei Schritten ("Wirklich entfernen?", 8 s - 3 bis 4 s waren zum Lesen zu kurz, Nr. 076) - der Zustand
        // ueberlebt das Neuzeichnen der Liste
        var sure = H.rmSure && H.rmSure.dev === x.device && H.rmSure.until > Date.now();
        var rm = btn(sure ? T('Wirklich entfernen?') : T('Entfernen'), 'cl-pill cl-pl-rm' + (sure ? ' sure' : ''), function () {
          if (!(H.rmSure && H.rmSure.dev === x.device && H.rmSure.until > Date.now())) {
            H.rmSure = { dev: x.device, until: Date.now() + 8000 }; hornList(R);
            setTimeout(function () { if (H.rmSure && H.rmSure.dev === x.device && H.rmSure.until <= Date.now()) { H.rmSure = null; hornList(R); } }, 8100);
            return;
          }
          H.rmSure = null;
          hornMod(R, x, 'remove');
        }, T('{name} aus dem Anruf entfernen', { name: x.name || '?' }));
        b.appendChild(rm); li.appendChild(b);
      }
      ul.appendChild(li);
    });
    p.appendChild(ul);
    awayList(R, p);
    focusBack(p, fk);
  }
  function hornMod(R, x, action) {
    api('POST', '/api/calls/' + R.id + '/moderate', { device: myDev().id, target: x.device, action: action }).then(function () {
      HK.toast(action === 'mute' ? T('{name} wurde stummgeschaltet.', { name: x.name || '?' }) : T('{name} wurde aus dem Anruf entfernt.', { name: x.name || '?' }));
    }).catch(function (e) { HK.toast(e.message); });
  }
  // Ereignis call.mod (Gastgeber hat dieses Geraet stummgeschaltet bzw. diese Person entfernt)
  function hornModIn(d) {
    var R = C; if (!R || R.id !== d.call_id || R.done) return;
    var me_ = myDev().id;
    if (d.action === 'mute' && d.device === me_ && d.why === 'handover') {
      // 2.5 (L2): ein anderes eigenes Geraet hat die Fuehrung - dieses bleibt still als Begleitgeraet
      if (R.ho) { clearTimeout(R.hoT); clearInterval(R.hoI); R.ho = null; }
      R.companion = true; R.took = false;
      if (R.mic) setMic(R, false);
      setSpk(R, false);
      HK.toast(T('Ein anderes eigenes Gerät führt den Anruf – dieses bleibt als Begleitgerät dabei.'), null, null, 8000);
    } else if (d.action === 'mute' && d.device === me_) {
      if (R.mic) setMic(R, false);
      // Nr. 074: laenger sichtbar (der Hinweis lag frueher unter dem Anruffenster)
      HK.toast(T('{name} hat dich stummgeschaltet. Du kannst das Mikrofon selbst wieder einschalten.', { name: d.by || '?' }), null, null, 8000);
    } else if (d.action === 'remove') {
      api('GET', '/api/calls/' + R.id + '?device=' + q(me_)).then(function (r) {
        if (live(R) && (r.call.mine || []).indexOf(me_) < 0) hornRemoved(R, d.by);
      }).catch(function () {});
    }
  }
  function hornRemoved(R, by) {
    R.ending = true;
    finish(R, by ? T('{name} hat dich aus dem Anruf entfernt.', { name: by }) : T('Du wurdest aus dem Anruf entfernt.'), 'info');
  }
  function hornClose(R) {
    var H = R.horn; if (!H) return;
    clearInterval(H.monT); clearInterval(H.spkT); clearInterval(H.arT); clearTimeout(H.rcT); H.rcT = null; H.monT = null; H.arT = null;
    hornConns(R).concat(H.olds).forEach(function (c) { hornConnClose(R, c); });
    H.cur = H.next = H.side = null; H.olds = [];
  }
  function hornStop(R) {
    var H = R.horn; if (!H) return;
    hornClose(R);
    clearTimeout(H.ackT); clearTimeout(H.rekeyT); clearTimeout(H.stT);
    Object.keys(H.tiles).forEach(function (d) { H.tiles[d].v.srcObject = null; H.tiles[d].box.remove(); });
    H.tiles = {};
    if (R.ui) {
      var x = R.ui.w.querySelector('.cl-plist'), y = R.ui.w.querySelector('.cl-rpop'); if (x) x.remove(); if (y) y.remove();
      if (R.ui.hs) { R.ui.hs.srcObject = null; R.ui.hs.remove(); R.ui.hs = null; }
      if (R.ui.hbig) { R.ui.hbig.remove(); R.ui.hbig = null; }
      R.ui.w.classList.remove('horn', 'horn-strip', 'horn-scr');
    }
    if (H.X) H.X.close();
  }
  // Vor dem Start eines Gruppenanrufs: kein Knoten bereit und die Gruppe ist groesser als die Mesh-Grenze -> Hinweis
  function hornHintNeeded(chat, video) {
    // Foederierter Chat (Nr. 118): ob ein Knoten bereitsteht, entscheidet das Heim (geteilte Knoten anderer Server, Kaskade);
    // der Server nennt beim Mesh-Rueckfall selbst den Grund (call.horn_mesh) - hier nicht nur die eigenen Knoten befragen
    if (chat && chat.fed) return false;
    var n = chat && chat.members ? chat.members.length : 0, lim = cfg && cfg.limits ? (video ? cfg.limits.endpoints_video : cfg.limits.endpoints_audio) : 0;
    var mc = myCaps();                                 // A3 S10: mit Tunnel der Huelle; B2: Browser mit Rahmen-Weg
    var ready = cfg && (mc.indexOf('ws') >= 0 && cfg.horn_ready_ws != null ? cfg.horn_ready_ws
      : mc.indexOf('frames') >= 0 && cfg.horn_ready_frames != null ? cfg.horn_ready_frames : cfg.horn_ready);
    return !!(cfg && feat('horn') && ready === false && lim && n > lim);
  }
  function hornMeshHint(chat, video) {
    if (!hornHintNeeded(chat, video) || document.querySelector('.cl-hint-page')) return Promise.resolve(!document.querySelector('.cl-hint-page'));
    return new Promise(function (ok) {
      var back = el('div', 'cl-hint-back'), box = el('div', 'cl-hint cl-hint-page'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
      box.setAttribute('aria-label', T('Gruppenanruf'));
      box.appendChild(el('b', null, T('Kein Knoten für große Gruppenanrufe bereit')));
      box.appendChild(el('p', null, T('Der Anruf läuft deshalb direkt zwischen den Geräten. Dabei können höchstens {v} Geräte mit Video bzw. {a} nur mit Ton teilnehmen.',
                                       { v: cfg.limits.endpoints_video, a: cfg.limits.endpoints_audio })));
      box.appendChild(el('p', 'cl-hint-s', T('Bitte die Verwaltung, einen Gjallarhorn-Knoten bereitzustellen – dann geht es mit bis zu 12 bzw. 25 Personen mit Video.')));
      var row = el('div', 'cl-hint-b'), done = function (v) { box.remove(); back.remove(); ok(v); };
      row.appendChild(btn(T('Abbrechen'), 'cl-pill cl-hint-no', function () { done(false); }));
      row.appendChild(btn(T('Trotzdem anrufen'), 'cl-pill cl-hint-go', function () { done(true); }));
      box.appendChild(row);
      back.addEventListener('click', function () { done(false); });
      box.addEventListener('keydown', function (e) { if (e.key === 'Escape') done(false); });
      document.body.appendChild(back); document.body.appendChild(box);
      var go = box.querySelector('.cl-hint-go'); if (go) go.focus({ preventScroll: true });
    });
  }

  // 2.5 P10: Knoten eines anderen Servers (Teilen an), den die Seite noch nicht kennt (CSP connect-src stammt vom Laden
  // der Seite) - klar sagen, dass ein Neuladen hilft
  document.addEventListener('securitypolicyviolation', function (e) {
    var R = C, u = String(e.blockedURI || '');
    if (!R || !R.horn || !/^(https|wss):/.test(u) || !/connect-src/.test(e.effectiveDirective || e.violatedDirective || '')) return;
    var host = u.replace(/^[a-z]+:\/\//, '').split('/')[0];
    R.horn.fedErr = T('Der Knoten {node} ist für diese Seite noch nicht freigegeben – bitte die Seite neu laden.', { node: host });
    hornNote(R, R.horn.fedErr);
  });

  // --- Live-Ereignisse ---------------------------------------------------------------------------------------------
  document.addEventListener('hk-live', function (e) {
    var t = e.detail.type, d = e.detail.data || {};
    if (t === 'call.ring') {
      // nachgeholte Ereignisse (Last-Event-ID) koennen alt sein: Zustand pruefen, bevor es klingelt
      api('GET', '/api/calls/' + d.call_id).then(function (r) {
        if (r.call.state === 'ringing' && r.call.role === 'callee') ring(Object.assign({}, d, { expires_in: r.call.expires_in }));
      }).catch(function () {});
    } else if (t === 'call.signal') signalIn(d);
    else if (t === 'call.quiet') {                    // 2.6 (2029-5 B): zurueckgehalten (eigenes Nicht stoeren) - nur still anzeigen
      if (d.call_id && !(d.kind === 'group' && !d.dm) && !RINGS[d.call_id] && !GONE[d.call_id] && !(C && C.id === d.call_id)) {
        api('GET', '/api/calls/' + d.call_id).then(function (r) {     // nachgeholte Ereignisse koennen alt sein
          var k = r.call, g = k.kind === 'group';
          var on = k.state !== 'ended' && (g ? k.invite === 'ringing' && !(k.mine || []).length : k.state === 'ringing' && k.role === 'callee');
          if (on && !RINGS[d.call_id] && !GONE[d.call_id]) holdBar(Object.assign({}, d, { group: g, expires_in: k.expires_in != null ? k.expires_in : k.ring_s }), 'quiet');
        }).catch(function () {});
      }
    } else if (t === 'call.invite') {                   // 2.4: Gruppenanruf klingelt (grosse Gruppen: still, nur die Leiste)
      if (C && C.id === d.call_id) { /* schon dabei */ }
      else if (GONE[d.call_id]) {                     // 2.5 (L7): erneut geklingelt (dieses Klingeln war schon vorbei) -
        api('GET', '/api/calls/' + d.call_id).then(function (r) {      // nur, wenn die Einladung jetzt wirklich klingelt
          var k = r.call;
          if (!k || k.state === 'ended' || k.invite !== 'ringing' || (k.mine || []).length || (C && C.id === d.call_id)) return;
          delete GONE[d.call_id];
          ring(Object.assign({}, d, { group: true, expires_in: k.invite_since && k.now ? Math.max(5, k.invite_since + (k.ring_s || 45) - k.now) : undefined }));
        }).catch(function () {});
      } else ring(Object.assign({}, d, { group: true }));
      runCheck();
    } else if (t === 'call.topo') {                   // Horn-Fix: Anruf ueber Knoten laeuft jetzt direkt
      // nur im Raum (noch beim Beitreten: die Antwort von /join schaltet selbst um); vorher die Liste frisch holen, damit
      // "Angebot nur an groessere ID" fuer alle auf derselben Liste gilt (S11)
      if (C && C.id === d.call_id && C.horn && C.inRoom && d.topo === 'mesh') {
        var R0 = C;
        api('GET', '/api/calls/' + R0.id).then(function (r) {
          if (R0.horn && r && r.call && r.call.topo === 'mesh') { if (Array.isArray(r.call.legs)) R0.legs = r.call.legs; hornToMesh(R0, null); }
        }, function () { hornToMesh(R0, null); });
      }
    } else if (t === 'call.roster') {                 // 2.4: Teilnehmerliste (laufender Anruf, Leiste auf anderen Geraeten)
      if (C && C.id === d.call_id && C.ready) rosterIn(C, d.legs, d);
      runCheck();
    } else if (t === 'call.state') {
      // Gruppenanruf "aktiv" heisst nur: zwei sind dabei - die anderen klingeln weiter; "declined": eigene Einladung
      if (d.state === 'ended' || d.state === 'declined' || (d.state === 'active' && (d.kind !== 'group' || d.dm))) unring(d.call_id);
      if (d.state === 'ended') {
        hideRun(d.call_id);
        Object.keys(RINGS).forEach(function (id) { if (id !== d.call_id) holdCheck(id); });   // 2381: anderes Gespraech vorbei
      }
      runCheck();
      var c = C;
      if (c && c.id === d.call_id) {
        if (d.state === 'ended') remoteEnded(c, d);
        else if (d.state === 'ringing' && typeof d.waiting === 'boolean' && c.role === 'caller' && c.ready && (!c.since || (c.horn && c.backSt))) {
          // Ticket 3314: ueber einen Knoten ist since schon beim Klingeln gesetzt - dann zaehlt das Freizeichen (backSt) als "noch am Klingeln"
          c.waiting = d.waiting; var tx = d.waiting ? T('Klopft an …') : c.kind === 'group' ? T('Klingelt bei den anderen …') : T('Klingelt …');   // 2.6
          if (c.horn && c.backSt) c.backSt = tx;
          status(c, tx);
        } else if (c.kind === 'group' || d.moved || (c.established && d.device && d.device !== c.peerDevice)) { /* 2.4: Raum - regelt die Teilnehmerliste */ }
        else if (d.state === 'active' && c.role === 'caller') {
          c.peerDevice = d.device; stopTone(); status(c, T('Verbinde …'));
          c.connT = setTimeout(function () { if (live(c) && !c.connected) iceFailed(c); }, 30000);
        } else if (d.state === 'active' && c.role === 'callee' && !c.ready && d.device !== myDev().id) {
          finish(c, T('Der Anruf wurde auf einem anderen Gerät angenommen.'), 'info');
        }
      }
    } else if (t === 'call.move') {                   // 2.5 (L9): 1:1 ist in eine neue Gruppe umgezogen (gleicher Anruf)
      if (C && C.id === d.call_id && !C.done) moveIn(C, d.from_chat, d.chat_id, null);
      else { var br0 = bridge(); if (br0 && br0.moved) br0.moved(d.from_chat, d.chat_id); }
      runCheck();
    } else if (t === 'call.mod') hornModIn(d);       // 2.5: Gastgeber hat stummgeschaltet bzw. entfernt
    else if (t === 'call.invites') {                  // 2.5 (L7): "Nicht dabei" hat sich geaendert
      if (C && C.id === d.call_id && C.ready && !C.done && invIn(C, d)) invDraw(C);
    }
    else if (t === 'resync' || t === 'live.hello') pending();   // 2.5 (Nr. 173): auch beim ersten hello (Luecke nach dem Laden)
  });
  // Seite neu geladen/geoeffnet, waehrend es klingelt
  // 2.4: dazu Gruppenanrufe (Einladung klingelt) und die Leiste "Anruf laeuft" (anderes eigenes Geraet, Gruppe im Chat)
  function pending() {
    var t0 = Date.now();
    api('GET', '/api/calls/active').then(function (r) {
      var seen = {};
      (r.calls || []).forEach(function (x) {
        seen[x.id] = true;
        if (x.role === 'callee' && x.state === 'ringing' && !RINGS[x.id] && !(C && C.id === x.id))
          ring({ call_id: x.id, chat_id: x.chat_id, media: x.media, from: x.peer, ring_s: x.ring_s, expires_in: x.expires_in, waiting: !!x.waiting });
        else if (x.kind === 'group' && (x.mine || []).length && RINGS[x.id] && !(C && C.id === x.id)) unring(x.id);   // eigenes Geraet ist dabei
        else if (x.kind === 'group' && x.invite === 'ringing' && !(x.mine || []).length && !RINGS[x.id] && !(C && C.id === x.id)
                 && Date.now() / 1000 - (x.invite_since || x.created) < (x.ring_s || 45))      // L7: erneut geklingelt -> ab invite_since
          ring({ call_id: x.id, chat_id: x.chat_id, media: x.media, from: x.from, group: true, dm: !!x.dm, silent: !!x.silent, ring_s: x.ring_s,
                 waiting: !!x.waiting, expires_in: Math.max(5, (x.invite_since || x.created) + (x.ring_s || 45) - Date.now() / 1000) });
        runBar(x);
      });
      Object.keys(RUN).forEach(function (id) { if (!seen[id]) hideRun(id); });
      // 2.5 (Nr. 173): 1:1-Anruf klingelt hier noch, ist aber vorbei (Ende-Ereignis kam, bevor der Live-Kanal stand) -
      // nur Klingeln, die schon vor dieser Abfrage da waren
      // 2.6: stille Leisten (call.quiet) stehen nicht in /active - die raeumen Ende-Ereignis, Zeitgrenze und Nachsehen
      Object.keys(RINGS).forEach(function (id) { var g = RINGS[id]; if (!seen[id] && !g.d.group && g.hold !== 'quiet' && g.at < t0) unring(id); });
    }).catch(function () {});
  }
  // Ohne Live-Kanal (Proxy puffert SSE o. Ae.): Klingeln und Signale abfragen
  function sse() { return !!(window.HKLive && window.HKLive.state && window.HKLive.state().sse); }
  setInterval(function () {
    if (sse()) return;
    var c = C;
    if (c && c.id && c.ready && !c.done && bridge()) {
      var after = Math.max.apply(null, [0].concat(Object.keys(c.seen).map(Number)));
      api('GET', '/api/calls/' + c.id + '?device=' + q(myDev().id) + '&after=' + after).then(function (r) {
        (r.signals || []).forEach(function (x) { signalIn(Object.assign({ call_id: c.id }, x)); });
        if (r.call.state === 'ended') remoteEnded(c, { reason: r.call.reason });
        else if (r.call.state === 'active' && c.role === 'caller' && !c.peerDevice) c.peerDevice = r.call.callee_device;
      }).catch(function () {});
    } else if (!document.hidden && Date.now() % 10000 < 3000) pending();
  }, 3000);
  window.addEventListener('beforeunload', function (e) { if (C && C.ready && !C.done) { e.preventDefault(); e.returnValue = ''; } });
  window.addEventListener('pagehide', function () {
    if (C && !C.done) diagFlush(C, true, true);
    if (C && C.id && !C.done) api('POST', '/api/calls/' + C.id + '/end', { reason: 'hangup', connected: anyConn(C), device: bridge() ? myDev().id : undefined }).catch(function () {});
  });

  // Chat-Seite: #call-<id>[-audio|-video] (aus einer Mitteilung oder einem anderen Tab) -> annehmen bzw. klingeln lassen
  function route() {
    var j = /^#join-([0-9a-f]{32})-(member|companion|handover)(-video)?$/.exec(location.hash);   // 2.4: beitreten (Leiste, Mitteilung)
    if (j) {
      var k = 0, go2 = function () {
        if (!bridge()) { if (++k < 80) return setTimeout(go2, 250); HK.toast(T('Zum Annehmen erst Chats auf diesem Gerät einrichten bzw. entsperren.')); return; }
        history.replaceState(null, '', location.pathname);
        join(j[1], j[2], !!j[3]);
      };
      go2();
      return;
    }
    var m = /^#call-([0-9a-f]{32})(?:-(audio|video))?$/.exec(location.hash);
    if (!m) return;
    var n = 0, go = function () {
      if (!bridge()) { if (++n < 80) return setTimeout(go, 250); HK.toast(T('Zum Annehmen erst Chats auf diesem Gerät einrichten bzw. entsperren.')); return; }
      if (C && C.id === m[1]) return;
      api('GET', '/api/calls/' + m[1]).then(function (r) {
        var g = r.call.kind === 'group';                // 2.5: Raum-Anruf (auch 1:1 ueber Knoten) = beitreten
        if (m[2]) { if (g) { history.replaceState(null, '', location.pathname); join(m[1], 'member', m[2] === 'video'); } else answer(m[1], m[2] === 'video'); return; }
        if (r.call.state === 'ringing' && r.call.role === 'callee' && r.call.quiet) holdBar({ call_id: r.call.id, chat_id: r.call.chat_id, media: r.call.media, from: r.call.peer, expires_in: r.call.expires_in }, 'quiet');
        else if (r.call.state === 'ringing' && r.call.role === 'callee') ring({ call_id: r.call.id, chat_id: r.call.chat_id, media: r.call.media, from: r.call.peer, expires_in: r.call.expires_in, waiting: !!r.call.waiting });
        else if (g && r.call.dm && r.call.quiet && r.call.state !== 'ended' && r.call.invite === 'ringing')     // 2.6: 1:1 ueber Knoten, Nicht stoeren
          holdBar({ call_id: r.call.id, chat_id: r.call.chat_id, media: r.call.media, from: r.call.from, group: true, dm: true, expires_in: r.call.expires_in || r.call.ring_s }, 'quiet');
        else if (g && r.call.state !== 'ended' && r.call.invite === 'ringing') ring({ call_id: r.call.id, chat_id: r.call.chat_id, media: r.call.media, from: r.call.from,
                                                                                      group: true, dm: !!r.call.dm, ring_s: r.call.ring_s, expires_in: r.call.expires_in || r.call.ring_s,
                                                                                      waiting: !!r.call.waiting });
        else { HK.toast(T('Der Anruf ist schon beendet.')); history.replaceState(null, '', location.pathname); }
      }).catch(function () {});
    };
    go();
  }
  if (CHATS) { window.addEventListener('hashchange', route); route(); }

  // Knoepfe im Kopf des Direkt-Chats (chat.js ruft head(chat) beim Zeichnen)
  function head(chat) {
    var a = document.getElementById('ct-call-a'), v = document.getElementById('ct-call-v');
    if (!a || !v) return;
    // 2.4 E5: in Gruppen-, freien und Seiten-Chats nur, wenn der Server es meldet (chat.call.group: alle beteiligten Server
    // koennen calls3) und dieser Client "multi" kann
    var grp = !!(chat && chat.kind !== 'dm' && chat.call && chat.call.group && myCaps().indexOf('multi') >= 0);
    var on = !!(chat && cfg && cfg.enabled && window.RTCPeerConnection && (chat.kind === 'dm' ? !((chat.v === 2 || chat.v === 3) && (chat.request || chat.readonly)) : grp));
    a.hidden = v.hidden = !on;
    var ta = grp ? T('Gruppenanruf') : T('Anrufen'), tv = grp ? T('Gruppen-Videoanruf') : T('Videoanruf');
    a.title = ta; a.setAttribute('aria-label', ta); v.title = tv; v.setAttribute('aria-label', tv);
  }
  if (CHATS) {
    var a0 = document.getElementById('ct-call-a'), v0 = document.getElementById('ct-call-v');
    var cur = function () { return window.HKChat && window.HKChat.callApi && window.HKChat.callApi.cur(); };
    if (a0) a0.addEventListener('click', function () { start(cur(), false); });
    if (v0) v0.addEventListener('click', function () { start(cur(), true); });
    config().then(function () { head(cur()); capsReport(); }).catch(function () {});
  }
  // 2.4: Faehigkeiten dieses Geraets dem Server melden (PUT /api/calls/caps) - zu Gruppenanrufen eingeladen wird nur, wer
  // ein Geraet mit "multi" hat. Einmal je Seite, sobald die Chat-Schluessel bereit sind.
  var capsSent = '', capsTry = 0;
  function capsReport() {
    if (!bridge() || !cfg) { if (CHATS && !capsSent && ++capsTry < 120) setTimeout(capsReport, 1500); return; }
    var dv = myDev().id, cs = myCaps().join(',');
    if (capsSent === dv + '|' + cs) return;
    capsSent = dv + '|' + cs;
    api('PUT', '/api/calls/caps', { device: dv, caps: myCaps() }).catch(function () { capsSent = ''; });
  }
  setTimeout(pending, CHATS ? 1500 : 800);

  // --- 2.5 Tastenkuerzel (MEETING-SPEC §6.3) - nur bei offenem, grossem Anruffenster; Buchstaben nicht in Textfeldern -------
  function meetPage(c, d) {
    var R = roomOf(c), mt = mtOf(R);
    if (!R.ui || !mt.view || mt.view.layout !== 'gallery' || mt.view.pages <= 1) return false;
    var p = Math.max(0, Math.min(mt.view.pages - 1, mt.page + d));
    if (p === mt.page) return false;
    mt.page = p; drawTiles(R); idlePoke(R);
    return true;
  }
  function KEYS() {
    var mac = /Mac|iPhone|iPad/.test(navigator.platform || ''), ctl = mac ? '⌘' : T('Strg');
    return [['M', T('Mikrofon an/aus')], ['V', T('Kamera an/aus')], ['S', T('Bildschirm teilen/beenden')], ['L', T('Layout-Menü öffnen')],
      ['G / P / A', T('Galerie / Sprecher / Auto')], ['F', T('Vollbild')], ['[ ]', T('Seite zurück/vor (Galerie)')], ['Esc', T('Lösen, Vollbild verlassen, Menü schließen')],
      ['␣', T('Gedrückt halten: sprechen, wenn stumm')], [ctl + ' + / − / 0', T('Geteilten Bildschirm zoomen')], ['?', T('Liste der Kürzel')]];
  }
  function keysDialog(R) {
    var w = R.ui.w, d = w.querySelector('.cl-keys');
    if (d) { d.remove(); idlePoke(R); return; }
    d = el('div', 'cl-keys'); d.setAttribute('role', 'dialog'); d.setAttribute('aria-label', T('Tastenkürzel'));
    var hd = el('div', 'cl-plist-h'); hd.appendChild(el('b', null, T('Tastenkürzel')));
    var cl = btn(icon('x'), 'cl-mini', function () { d.remove(); idlePoke(R); }, T('Schließen')); hd.appendChild(cl); d.appendChild(hd);
    var tb = el('dl', 'cl-keys-l');
    KEYS().forEach(function (k) { tb.appendChild(el('dt', null, k[0])); tb.appendChild(el('dd', null, k[1])); });
    d.appendChild(tb);
    d.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); d.remove(); idlePoke(R); } });
    w.appendChild(d); cl.focus({ preventScroll: true }); idleCheck(R);
  }
  document.addEventListener('keydown', function (e) {
    var R = C; if (!R || !R.ui || R.done || R.ui.w.classList.contains('small') || !MT) return;
    var tg = e.target, typing = !!tg && (tg.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(tg.tagName || ''));
    if (tg && tg.closest && tg.closest('.cl-hint')) return;
    var mod = e.ctrlKey || e.metaKey, k = e.key;
    if (k === 'Escape') {                              // Pin loesen, Vollbild verlassen, Menue schliessen (in dieser Reihenfolge)
      var mt = mtOf(R);
      if (mt.pin || (R.horn && R.horn.pin)) { e.preventDefault(); meetPin(R, mt.pin || R.horn.pin); return; }
      if (fsEl()) { (document.exitFullscreen || document.webkitExitFullscreen).call(document); return; }
      if (R.ui.w.classList.contains('pseudo-full')) { R.ui.w.classList.remove('pseudo-full'); idlePoke(R); return; }
      if (R.ui.w.querySelector('.cl-lmenu')) { layoutMenu(R, false); return; }
      if (mt.zoom > 1) { meetZoom(R, 1); }
      return;
    }
    if (mod && !e.altKey && (k === '+' || k === '=' || k === '-' || k === '0') && meetStageVid(R)) {
      e.preventDefault(); var z = mtOf(R).zoom;
      meetZoom(R, k === '0' ? 1 : k === '-' ? z / 1.25 : z * 1.25, k !== '0');
      return;
    }
    if (mod && e.shiftKey && !e.altKey && !typing) {   // Mac: Cmd+Shift+M / V, Strg/Cmd+Shift+P Teilnehmerliste
      var kk = k.toLowerCase();
      if (kk === 'm') { e.preventDefault(); toggleMic(R); return; }
      if (kk === 'v') { e.preventDefault(); if (R.local) toggleCam(R); return; }
      if (kk === 'p') { var pb = R.ui.ctl.querySelector('.cl-people'); if (pb) { e.preventDefault(); pb.click(); } return; }
    }
    if (typing || mod || e.altKey) return;
    if (k === ' ' && !e.repeat && !R.mic && !R.companion && !(tg && /^(BUTTON|A)$/.test(tg.tagName || ''))) {
      e.preventDefault(); R.ptt = true; setMic(R, true); return;
    }
    if (e.repeat) return;
    switch (k.length === 1 ? k.toLowerCase() : k) {
      case 'm': toggleMic(R); break;
      case 'v': if (R.local) toggleCam(R); break;
      case 's': if (navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia && !mobile && (links(R).length || R.horn)) toggleScreen(R); break;
      case 'l': if (layoutBtnOn(R)) layoutMenu(R); else return; break;
      case 'g': layoutSet(R, 'gallery'); break;
      case 'p': layoutSet(R, 'speaker'); break;
      case 'a': layoutSet(R, 'auto'); break;
      case 'f': meetFull(R); break;
      case '[': case 'PageUp': if (!meetPage(R, -1)) return; break;
      case ']': case 'PageDown': if (!meetPage(R, 1)) return; break;
      case '?': keysDialog(R); break;
      default: return;
    }
    e.preventDefault();
  });
  document.addEventListener('keyup', function (e) {
    var R = C; if (!R || !R.ptt || e.key !== ' ') return;
    R.ptt = false; if (live(R)) setMic(R, false);
  });
  // Swipen auf Touch: Galerie-Seiten
  document.addEventListener('touchstart', function (e) { var R = C; if (R && R.ui && e.touches.length === 1 && R.ui.mgrid.contains(e.target)) R.ui.sw = { x: e.touches[0].clientX, y: e.touches[0].clientY }; }, { passive: true });
  document.addEventListener('touchend', function (e) {
    var R = C; if (!R || !R.ui || !R.ui.sw) return;
    var t = e.changedTouches[0], dx = t.clientX - R.ui.sw.x, dy = t.clientY - R.ui.sw.y; R.ui.sw = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) meetPage(R, dx < 0 ? 1 : -1);
  }, { passive: true });
  document.addEventListener('fullscreenchange', function () { var R = C; if (R && R.ui) { R.ui.w.classList.toggle('fs', !!fsEl()); if (R.meshOn) meetSoon(R); idlePoke(R); } });

  window.HKCalls = { head: head, start: start,
  // 3403 (Tests): Fristen der Medienanfrage in ms ({ ms, prompt }), Vorgabe MEDIA_FRIST
  mediaFrist: null,
  // 2.5 (Anruf-Huelle): laeuft hier ein Anruf bzw. wird er aufgebaut (auch Raum, Knoten, Meeting)?
  busy: function () { return !!(C && !C.done); },
  state: function () {
    return C ? { id: C.id, role: C.role, connected: C.connected, verified: C.verified, path: C.path, bytesIn: C.bytesIn || 0,
                 mic: C.mic, cam: !!C.cam, screen: !!C.screen, remote: C.remoteState,
                 audio: Object.assign({ state: C.snd || '', blocked: !!C.audioBlocked }, C.audio || {}),
                 // 2.4 (saga-call v3)
                 v3: { caps: myCaps(), peerCaps: C.peerCaps, established: C.established, pc: C.peerDevice ? pcId(C) : '', polite: C.peerDevice ? polite(C) : null,
                       n: C.n, remoteN: C.remoteN, restarts: C.restarts, tries: C.tries || 0, restarting: C.restarting, net: C.net, pip: C.pip, pipKind: pipKind(),
                       wantSent: C.wantSent, rates: C.applied || {}, sent: C.sent,
                       signaling: C.pc ? C.pc.signalingState : '', ice: C.pc ? C.pc.iceConnectionState : '', ufrag: C.pc ? remoteUfrag(C) : null } } : null;
  }, ringing: function () { return Object.keys(RINGS).filter(function (id) { return !RINGS[id].hold; }); },
  // 2.6 (Bugs-DB 2393, Tests): Entscheidung "eigenes Gespraech woanders?" ohne Netz (calls, wartender Anruf, Gespraech hier,
  // gerade hier beendet, eigene Geraete-ID)
  busyIn: busyIn,
  // 2.6 (2029-5 B, Tests): Leisten fuer Anklopfen ('wait') und zurueckgehaltene Anrufe ('quiet') - ohne Klingeln
  held: function () { return Object.keys(RINGS).filter(function (id) { return RINGS[id].hold; }).map(function (id) {
    var r = RINGS[id]; return { id: id, mode: r.hold, inCall: !r.box.classList.contains('cl-hold-page'), text: r.box.getAttribute('aria-label'),
                                           go: !!r.box.querySelector('.cl-hold-go'), note: r.box.querySelector('.cl-hold-t').textContent }; }); },
  // 2.4 E3: Bildschirm - Betriebsart, eigene/fremde m-Zeilen, was gross und klein gezeigt wird
  screen: function () {
    var c = C; if (!c) return null;
    var big = c.ui && c.ui.rv.srcObject && c.ui.rv.srcObject.getVideoTracks()[0], sm = c.ui && c.ui.rv2.srcObject && c.ui.rv2.srcObject.getVideoTracks()[0];
    var rvt = remoteVideo(c), role = function (t) { return !t ? '' : t === rvt.screenAny ? 'screen' : t === rvt.camAny ? 'cam' : '?'; };
    var mv = c.meshOn && c.mt && c.mt.view, chip = '';
    if (mv) {                                          // 2.5 Meeting-Ansicht: gross = Buehne, klein = erste Kachel mit Bild im Streifen
      var kind = function (id) { var E = id && c.mt.els[id]; return !E || !E.track ? '' : E.t.kind === 'screen' ? 'screen' : 'cam'; };
      big = null; sm = null;
      var bk = kind(mv.stage), sk = '';
      mv.strip.some(function (id) { var E = c.mt.els[id]; if (E && !E.t.me && E.track) { sk = kind(id); return true; } return false; });
      role = function (t) { return t === 'B' ? bk : t === 'S' ? sk : ''; }; big = 'B'; sm = 'S';
      if (c.ui && !c.ui.mchip.hidden) chip = c.ui.mchipT.textContent;
    }
    var mt = myTracks(c);
    return { mode: c.scrMode, sharing: !!c.screen, caps: canScreen2(c), mine: mt.tracks, msid: mt.msid, screenMid: myScreenMid(c),
             hint: c.screen ? c.screen.contentHint : '', audio: !!c.mix, camPaused: !!c.camPaused, starts: c.shareStarts,
             scrDir: c.scrTr ? c.scrTr.direction : '', scrCur: c.scrTr ? c.scrTr.currentDirection : '',
             mlines: c.pc && c.pc.localDescription ? (c.pc.localDescription.sdp.match(/^m=/gm) || []).length : 0,
             peerTracks: c.peerTracks, remoteMid: c.remoteState.screenMid, big: role(big), small: role(sm), swap: c.swap,
             bar: c.ui && !c.ui.share.hidden ? c.ui.share.textContent : chip, hintOpen: !!(c.ui && c.ui.hint),
             audioTrack: c.pc && audioSender(c) && audioSender(c).track ? (c.mix && audioSender(c).track === c.mix.out ? 'mix' : 'mic') : '' };
  },
  // 2.4 E4/E5: Raum - Verbindungen je Geraet, Liste, Ansicht, Begleitgeraet, Sprecher (Tests, Diagnose)
  room: function () {
    var R = C; if (!R) return null;
    return { id: R.id, kind: R.kind, dm: !!R.dm, chat_id: R.chat_id || null, title: R.title || '', companion: !!R.companion, ho: !!R.ho, inRoom: !!R.inRoom, mic: R.mic, micOn: micOn(R), micStuck: micStuck(R), spkOut: R.spkOut, mesh: meshView(R),
             cam: !!(R.cam && R.cam.readyState === 'live'),
             ring: !!(R.ui && R.ui.w.classList.contains('cl-spkring')),   // 2125: Sprechring erlaubt (ab 3 Personen)
             // 2472: eigene Kachel im Mesh - da?, eigener Pegel (Alter in ms, Zahl der Messungen: Messtakt)
             meshSelf: R.mt ? { tile: meshSelfTile(R), level: (R.mt.self || {}).selfLevel || 0, age: (R.mt.self || {}).selfAt ? Date.now() - R.mt.self.selfAt : null, n: (R.mt.self || {}).n || 0 } : null,
             // 2.5: Kacheln anderer (ohne die eigene) - in der Meeting-Ansicht die Kacheln je Person/Bildschirm
             tiles: R.ui ? (R.meshOn && R.mt ? Object.keys(R.mt.els).filter(function (k) { return !R.mt.els[k].t.me; }).length : R.ui.grid.children.length) : 0,
             meet: R.meshOn && R.mt ? Object.assign({ pin: R.mt.pin, stageWho: R.mt.pick && R.mt.pick.cur, idle: R.ui ? R.ui.w.classList.contains('idle') : false,
               els: Object.keys(R.mt.els).map(function (k) { var E = R.mt.els[k]; return { id: k, kind: E.t.kind, me: !!E.t.me, video: E.box.classList.contains('has-video'), track: !!E.track, label: E.box.getAttribute('aria-label') }; }) }, R.mt.view) : null,
             idle: R.ui ? R.ui.w.classList.contains('idle') : false,
             topo: R.call ? R.call.topo || '' : '', direct: R.directNote || '', horn: !!R.horn,   // Horn-Fix: Rueckfall auf direkt
             speaker: R.spk || null, since: R.since || 0, legs: (R.legs || []).map(function (x) { return x.device; }), diag: diagSnap(R),
             links: links(R).map(function (L) {
               var E = els(L);
               return { device: L.peerDevice, me: !!(L.peer && L.peer.me), name: (L.peer && L.peer.name) || '', connected: L.connected, established: L.established,
                        verified: L.verified, pc: L.peerDevice ? pcId(L) : '', role: L.role, path: L.path, rates: L.applied || {}, bytesIn: L.bytesIn || 0,
                        audio: L.audio || {}, playing: !!(E && E.ra && E.ra.srcObject && !E.ra.paused), muted: !!(E && E.ra && E.ra.muted), quiet: quiet(L),
                        remote: L.remoteState, level: L.level || 0, screen: L.scrMode };
             }) };
  },
  join: join, running: function () { return Object.keys(RUN); },
  // 2.5 Gjallarhorn: Knoten, Weg, Beine, Zuordnung, Kacheln (Tests, Diagnose) und Zaehler des Frame-E2E-Workers
  // P5: dazu Verbindungen je Knoten (Wechsel), Messung, Ansicht, Standbilder, Sprechring, Runensiegel
  horn: function () {
    var R = C; if (!R || !R.horn) return null;
    var H = R.horn, cur = H.cur, legs = {};
    var legsOf = function (c) { var o = {}; Object.keys(c.legs).forEach(function (k) { var L = c.legs[k]; o[k] = { id: L.id, state: L.pc.connectionState, est: L.est || 0, slots: L.slots, ws: !!(L.ws && L.ws.readyState === 1) }; }); return o; };
    if (cur) legs = legsOf(cur);
    var up = !!cur && Object.keys(cur.legs).length > 0 && Object.keys(cur.legs).every(function (k) { return cur.legs[k].pc.connectionState === 'connected'; });
    return { id: R.id, node: cur && cur.node, url: cur && cur.url, path: cur ? cur.path : '', mode: H.X && H.X.mode, up: up, since: R.since || 0,
             csrc: cur ? cur.csrc : {}, mine: cur && cur.mine, key_n: H.key ? H.key.n : null, known: Object.keys(H.known), legs: legs, sent: H.sent || 0, st: H.st,
             hp: (R.legs || []).reduce(function (o, x) { var r = cur ? hornRef(x, cur) : x.hp; if (r) o[x.device] = r; return o; }, {}),
             conns: hornConns(R).map(function (c) { return { key: c.key, node: c.node, path: c.path, cur: c === cur, up: c.up, rx: c.rx, peers: Object.keys(c.peers).length, legs: legsOf(c) }; }),
             diag: diagSnap(R), switches: H.switches, switching: !!H.switching, meas: H.meas, ranked: H.ranked || null, note: H.note, view: H.view, net: cur && cur.net, q: cur && cur.q,
             ring: !!(R.ui && R.ui.w.classList.contains('cl-spkring')),
             self: H.self ? { speaking: H.self.box.classList.contains('speaking'), level: hornSelfLv(R) } : null, selfN: H.selfN || 0,
             runes: H.runes, host: hornHost(R), screen: !!R.screen, spk: H.spk || null, speaking: Object.keys(H.speaking), levels: H.levels || {}, lvSeen: !!H.lvSeen, errs: H.errs || [], bad: H.bad, log: H.log || [],
             tiles: Object.keys(H.tiles).map(function (d) { var x = H.tiles[d]; return { dev: d, video: !!x.track, live: !!(x.track && x.track.readyState === 'live'), still: x.box.classList.contains('still'),
                                                                                         big: x.box.classList.contains('big'), speaking: x.box.classList.contains('speaking'), muted: x.box.classList.contains('muted') }; }),
             shared: (function () { var s = hornSources(R).scr; return s ? { dev: s.dev, live: s.track.readyState === 'live' } : null; })() };
  },
  hornView: function (v) { if (C && C.horn) hornSetView(C, v); },
  hornSwitch: function (why) { if (C && C.horn) hornSwitch(C, why || 'lost'); },
  caps: function () { return config().then(function () { return myCaps(); }); },
  hornStats: function (reset) { return C && C.horn && C.horn.X ? C.horn.X.stats(reset) : Promise.resolve(null); },
  // 2.5 B2 (Tests, Diagnose): Rahmen-Weg der aktuellen Verbindung - Zustand der Schleife, Zaehler der WebSockets, Rate;
  // op "kill" laesst die WebSockets wie bei einem Netzabbruch fallen (Wiederverbinden pruefen)
  hornFrames: function (op) {
    var H = C && C.horn, cur = H && H.cur;
    if (!cur || !cur.fr) return Promise.resolve(null);
    if (op === 'kill') { H.X.worker.postMessage({ op: 'fr', a: 'kill', key: cur.key }); return Promise.resolve(true); }
    var f = cur.fr, legs = {};
    Object.keys(cur.legs).forEach(function (k) { legs[k] = { id: cur.legs[k].id, state: cur.legs[k].pc.connectionState, rc: cur.legs[k].rc || 0 }; });
    return new Promise(function (ok) {
      var id = 'st' + Date.now(), done = function (d) { if (d.id === id) { H.X.worker.removeEventListener('message', ln); ok(d.stats); } };
      var ln = function (m) { done(m.data || {}); };
      H.X.worker.addEventListener('message', ln);
      H.X.worker.postMessage({ op: 'fr', a: 'stats', id: id });
      setTimeout(function () { H.X.worker.removeEventListener('message', ln); ok(null); }, 2000);
    }).then(function (w) { return { state: f.state, rate: f.rate, st: f.st, legs: legs, worker: w, lvOn: f.lvOn, lv: f.lv }; });
  },
  // 2.4: fuer Tests und die Diagnose - ICE neu aushandeln (wie bei einem Netzwechsel), Bild-im-Bild, Regeltabelle
  restartIce: function () { return restartIce(C); }, pip: function (on) { if (!C) return Promise.resolve(false); return on === false ? (pipClose(C), Promise.resolve(true)) : pipOpen(C); },
  rules: rules, limits: { restartMax: RESTART_MAX, discS: DISC_S, failS: FAIL_S } };
})();
