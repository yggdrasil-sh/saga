// Saga 2.5 Gjallarhorn (Paket P5, Konzept v2 §1.2 H6/H7, §2.6): Entscheidungen des Web-Clients fuer Anrufe ueber Knoten -
// ohne DOM und ohne WebRTC, damit sie sich in Node pruefen lassen (tests/horn_logik.js). static/calls.js laedt die Datei
// bei Bedarf (window.SagaHorn) und fuehrt Messung, Beine, Live-Umschalten und Kachelansicht damit aus.
//
// - Punktzahl je Kandidat (kleiner = besser): rtt_p50 + 2*jitter + Lastabzug + (UDP fehlt ? 15 : 0) - (Anruf schon hier ? 25 : 0)
//   + (fuer dieses Geraet nur ueber den Rahmen-Weg erreichbar ? 30 : 0)
// - Umschalter mit Hysterese: Verbindung weg / Knoten leert sich -> sofort; anderer Knoten besser -> nur wenn >= 25 % UND
//   >= 30 ms besser, 20 s am Stueck, Mindestverweildauer 60 s, hoechstens 3 Wechsel je 10 min; UDP-Verlust > 20 % fuer 3 s
//   -> TCP am selben Knoten; UDP wieder ok fuer 30 s -> zurueck, hoechstens 1x je 5 min
// - Rueckweg (Bugs-DB 2201): vom Knoten ohne UDP (Tunnel-Knoten, Rahmen-Weg) zu einem Knoten, dessen UDP-Probe antwortet,
//   reicht "um BACK_MS besser" - Dauer, Verweildauer und Wechselgrenze wie oben
// - Kachelansicht bis 25: Spalten je Breite, Last-N (Desktop 9, Handy 4 bewegt, die uebrigen als Standbild mit Sprechring)
// - Qualitaetspunkt (Empfangsqualitaet) aus RTT, Verlust und Einfrieren ueber 30 s mit Hysterese; Anzeige des Wegs UDP / TCP / TLS
// - 2.6 (Bugs-DB 2263): sigKind - Typ eines entsiegelten Signals je Weg; reservierte dtmf/svc-join und Unbekanntes = 'unknown'
(function (root) {
  'use strict';
  var K = {
    PROBE_MS: 800,          // Messung beim Beitritt hoechstens so lange (parallel fuer alle Kandidaten)
    PINGS: 5,               // WSS-Pings je Kandidat
    MIN_PINGS: 3,           // Bugs-DB 2345: weniger gueltige Pings (unter Last kommen oft nur 1-3 an) = Messung unsicher, kein 'besser'-Kandidat
    NO_UDP_MS: 15,          // Abzug, wenn der Kandidat (oder das Geraet) kein UDP hat
    HERE_MS: 25,            // Bonus "Anruf laeuft schon auf diesem Knoten"
    // 2.5 B2 (Pruefer F1b): Abzug, wenn der Kandidat fuer dieses Geraet NUR ueber den Rahmen-Weg (saga-frames.1, TCP/WebSocket)
    // erreichbar ist - Tunnel-Knoten ohne UDP, ohne ICE-TCP und ohne TURN-TLS. 30 > HERE_MS: der Bonus "Anruf schon hier"
    // allein holt einen Browser nicht vom UDP-Knoten (horn-1) auf den Rahmen-Weg; zusammen mit NO_UDP_MS liegt der
    // Tunnel-Knoten 20 ms hinter einem gleich weit entfernten UDP-Knoten. Grund: Rahmen ueber TCP (Kopfblockade bei Verlust)
    // und mehr Rechenlast im Browser (Messung B2: 71-80 % gegen 57-64 % CPU ueber TURN). Gibt es nur Tunnel-Knoten, trifft
    // der Abzug alle gleich - dann bleibt es beim Rahmen-Weg.
    FRAMES_ONLY_MS: 30,
    LOAD_FROM: 0.7,         // ab 70 % Auslastung Abzug ...
    LOAD_MS: 200,           // ... (load - 0,7) * 200 ms, also bis 40 ms bei 90 %
    FULL: 0.9,              // ab 90 % voll: nur, wenn nichts anderes geht
    FULL_MS: 1000,
    BETTER_REL: 0.25,       // anderer Knoten besser: mindestens 25 % ...
    BETTER_MS: 30,          // ... und mindestens 30 ms
    BETTER_FOR: 20000,      // ... fuer 20 s am Stueck
    // Rueckweg (Bugs-DB 2201): Abzuege fuer fehlendes UDP und den Rahmen-Weg (zusammen 45 ms, mit dem Bonus "hier" des eigenen
    // Knotens 20 ms) sind kein Messrauschen - mit 25 %/30 ms kam ein Geraet, das auf den Tunnel-Knoten ausgewichen war, von
    // dort nie zum gleich weit entfernten Knoten mit UDP zurueck (der Beitritt haette diesen gewaehlt). Fuer diesen Weg
    // genuegen 10 ms; Dauer, Verweildauer und Wechselgrenze bleiben, die Gegenrichtung (UDP -> Tunnel) bleibt bei 25 %/30 ms.
    BACK_MS: 10,
    DWELL: 60000,           // Mindestverweildauer auf einem Knoten
    WINDOW: 600000,         // Fenster fuer die Wechselgrenze
    MAX_SWITCH: 3,          // hoechstens 3 Wechsel (wegen "besser") je 10 min
    LOST_MS: 2000,          // ICE disconnected laenger als 2 s = Verbindung weg
    UDP_LOSS: 0.2,          // UDP-Verlust ueber 20 % ...
    UDP_LOSS_FOR: 3000,     // ... fuer 3 s -> TCP am selben Knoten
    UDP_BACK_FOR: 30000,    // UDP wieder ok fuer 30 s -> zurueck
    UDP_BACK_EVERY: 300000, // hoechstens 1x je 5 min
    OVERLAP_MIN: 2000,      // make-before-break: altes Bein nach 2 s schliessen ...
    OVERLAP_MAX: 15000,     // ... solange dort noch andere sind, die noch nicht gewechselt haben, hoechstens 15 s
    LASTN_DESKTOP: 9, LASTN_MOBILE: 4, MAX_TILES: 25,
    // Bugs-DB 2202: meldet der Kodierer CPU-Grenze (qualityLimitationReason "cpu"), sind Messungen im Browser verzerrt (die
    // Hauptschleife verzoegert die Pings) - so lange und CPU_HOLD danach kein Wechsel wegen "besser" (Abbruch/Leeren weiter sofort)
    CPU_HOLD: 30000
  };

  function median(a) {
    var s = a.slice().sort(function (x, y) { return x - y; }), n = s.length;
    return !n ? NaN : n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
  }
  // Jitter = mittlere Abweichung aufeinanderfolgender RTTs (wie RFC 3550 ohne Glaettung)
  function jitter(a) {
    if (a.length < 2) return 0;
    var s = 0; for (var i = 1; i < a.length; i++) s += Math.abs(a[i] - a[i - 1]);
    return s / (a.length - 1);
  }
  function loadMs(load) {
    load = +load || 0;
    if (load >= K.FULL) return K.FULL_MS;
    return load > K.LOAD_FROM ? (load - K.LOAD_FROM) * K.LOAD_MS : 0;
  }
  // Kandidat fuer dieses Geraet nur ueber den Rahmen-Weg erreichbar? devFrames = Geraet nimmt fuer "ws" den Rahmen-Weg (Browser
  // ohne Huellen-Tunnel, calls.js hornFramesDev); udp = UDP fuer diesen Kandidaten nutzbar
  function framesOnly(cand, udp, devFrames) {
    return !!(devFrames && !udp && cand && cand.ws === true && cand.frames === true && cand.tcp === false && cand.tls === false);
  }
  // m = {ok, rtts:[ms], tls:ms, udp:ms|null}; cand = {here, udp, load, tcp, tls, ws, frames}
  function score(m, cand, devUdp, devFrames) {
    if (!m || !m.ok || !m.rtts || !m.rtts.length) return Infinity;
    var r = m.rtts, s = median(r) + 2 * jitter(r) + loadMs(cand && cand.load);
    var udp = !!(cand && cand.udp && devUdp !== false && m.udp != null);
    if (!udp) s += K.NO_UDP_MS;
    if (cand && cand.here) s -= K.HERE_MS;
    if (framesOnly(cand, udp, devFrames)) s += K.FRAMES_ONLY_MS;
    return Math.round(s * 10) / 10;
  }
  // Bugs-DB 2345: Punktzahl nur, wenn die Messung genug Pings hat; sonst Infinity (zaehlt nicht als "besser", beim Beitritt zuletzt)
  function scoreSure(m, cand, devUdp, devFrames) {
    return m && m.rtts && m.rtts.length >= K.MIN_PINGS ? score(m, cand, devUdp, devFrames) : Infinity;
  }
  // Kandidaten nach Punktzahl (unerreichbare zuletzt, bei Gleichstand die Reihenfolge des Servers)
  // 2345: duenn gemessene (score sicher = Infinity) nach den sicheren, untereinander nach roher Punktzahl, vor den unerreichbaren
  function rank(cands, meas, devUdp, devFrames) {
    return cands.map(function (c, i) {
      var m = meas[c.node];
      return { cand: c, m: m || null, score: scoreSure(m, c, devUdp, devFrames), raw: score(m, c, devUdp, devFrames), i: i };
    }).sort(function (a, b) {
      return a.score !== b.score ? a.score - b.score : a.raw !== b.raw ? a.raw - b.raw : a.i - b.i;
    });
  }
  function better(cur, other) {
    if (!isFinite(other)) return false;
    if (!isFinite(cur)) return true;
    return cur - other >= K.BETTER_MS && other <= cur * (1 - K.BETTER_REL);
  }
  // Rueckweg auf UDP? curPath = Weg der laufenden Verbindung, curCand = ihr Kandidat, c = anderer Kandidat, m = dessen Messung,
  // devUdp = Geraet kann UDP. Nur vom Knoten ohne UDP fuer dieses Geraet (Tunnel-Knoten, TCP-Knoten) zu einem mit UDP-Antwort.
  function back(curPath, curCand, c, m, devUdp) {
    return !!(curPath !== 'udp' && !(curCand && curCand.udp) && devUdp !== false && c && c.udp && m && m.ok && m.udp != null);
  }
  function backBetter(cur, other) {
    if (!isFinite(other)) return false;
    return !isFinite(cur) || cur - other >= K.BACK_MS;
  }

  // Umschalter mit Hysterese. now in ms. Zustand nur hier; der Aufrufer fuehrt den Wechsel aus und meldet ihn mit moved().
  function Switcher(o) {
    o = o || {};
    this.node = o.node || null; this.path = o.path || '';
    this.since = o.now || 0;          // auf diesem Knoten seit
    this.moves = [];                  // Zeitpunkte der Wechsel wegen "besser"
    this.cand = null; this.candSince = 0;
    this.lossSince = 0; this.udpOkSince = 0; this.udpBackAt = -Infinity;
    this.discSince = 0;
  }
  Switcher.prototype.moved = function (now, node, path, reason) {
    if (reason === 'better') this.moves.push(now);
    if (node !== this.node) this.since = now;
    this.node = node; this.path = path || this.path;
    this.cand = null; this.candSince = 0; this.lossSince = 0; this.discSince = 0;
    if (reason === 'udp') this.udpBackAt = now;
    if (path === 'udp') this.udpOkSince = 0;
  };
  Switcher.prototype.budget = function (now) {
    var w = now - K.WINDOW;
    this.moves = this.moves.filter(function (t) { return t > w; });
    return K.MAX_SWITCH - this.moves.length;
  };
  // Verbindung: state = schlechtester Zustand der Beine ('connected' | 'disconnected' | 'failed' | 'closed' | ...)
  Switcher.prototype.conn = function (now, state) {
    if (state === 'failed' || state === 'closed') return { act: 'switch', why: 'lost' };
    if (state === 'disconnected') {
      if (!this.discSince) this.discSince = now;
      if (now - this.discSince > K.LOST_MS) return { act: 'switch', why: 'lost' };
    } else this.discSince = 0;
    return null;
  };
  // Knoten meldet Leeren bzw. wurde entfernt
  Switcher.prototype.draining = function () { return { act: 'switch', why: 'draining' }; };
  // Laufende Beobachtung: cur = Punktzahl des aktuellen Knotens, others = [{node, score, back?}] (back: Rueckweg auf UDP, s. back())
  Switcher.prototype.observe = function (now, cur, others) {
    var best = null;
    (others || []).forEach(function (x) {
      if (x.node !== this.node && (x.back ? backBetter(cur, x.score) : better(cur, x.score)) && (!best || x.score < best.score)) best = x;
    }, this);
    if (!best) { this.cand = null; this.candSince = 0; return null; }
    if (!this.cand || this.cand !== best.node) { this.cand = best.node; this.candSince = now; return null; }
    if (now - this.candSince < K.BETTER_FOR) return null;
    if (now - this.since < K.DWELL) return null;
    if (this.budget(now) <= 0) return null;
    return { act: 'switch', why: 'better', to: best.node };
  };
  // UDP-Weg: Verlust (0..1) aus getStats; ok = UDP-Probe gelingt (fuer die Rueckkehr)
  Switcher.prototype.udp = function (now, loss, ok) {
    if (this.path === 'udp') {
      if (loss > K.UDP_LOSS) {
        if (!this.lossSince) this.lossSince = now;
        if (now - this.lossSince >= K.UDP_LOSS_FOR) return { act: 'path', why: 'udp-loss', path: 'tcp' };
      } else this.lossSince = 0;
      return null;
    }
    if (!ok) { this.udpOkSince = 0; return null; }
    if (!this.udpOkSince) this.udpOkSince = now;
    if (now - this.udpOkSince >= K.UDP_BACK_FOR && now - this.udpBackAt >= K.UDP_BACK_EVERY) return { act: 'path', why: 'udp', path: 'udp' };
    return null;
  };

  // Altes Bein beim Wechsel schliessen? up = Zeitpunkt, an dem das neue Bein Rahmen bekam; waiting = Zahl der anderen, die
  // noch nur ueber den alten Knoten zu erreichen sind
  function closeOld(now, up, waiting) {
    if (!up) return false;
    var d = now - up;
    return d >= K.OVERLAP_MAX || (d >= K.OVERLAP_MIN && !waiting);
  }

  // Kachelansicht: Spalten fuer n Kacheln bei Breite w (px). Handy: 2 Spalten (scrollbar ab 9).
  function cols(n, w) {
    if (w && w <= 640) return n <= 1 ? 1 : 2;
    return n <= 1 ? 1 : n <= 4 ? 2 : n <= 9 ? 3 : n <= 16 ? 4 : 5;
  }
  // Kacheln: devs = andere Geraete (Reihenfolge der Teilnehmerliste), moving = {dev: true} (hat gerade einen Bildplatz am
  // Knoten), speaker = Geraet des Sprecherplatzes. -> [{dev, moving, big}], hoechstens MAX_TILES (Rest: more)
  // Sprecheransicht (view 'speaker'): der Sprecher zuerst und gross, die anderen danach.
  function tiles(devs, moving, speaker, view) {
    var list = devs.slice(0, K.MAX_TILES).map(function (d) { return { dev: d, moving: !!moving[d], big: false }; });
    if (view === 'speaker' && list.length) {
      var i = -1; list.forEach(function (t, j) { if (t.dev === speaker) i = j; });
      if (i < 0) i = 0;
      var s = list.splice(i, 1)[0]; s.big = true; list.unshift(s);
    }
    return { list: list, more: Math.max(0, devs.length - K.MAX_TILES) };
  }
  function lastN(mobile) { return mobile ? K.LASTN_MOBILE : K.LASTN_DESKTOP; }

  // Qualitaetspunkt: q = {rtt ms, loss 0..1, freezes je Minute}
  function quality(q) {
    if (!q) return '';
    var rtt = +q.rtt || 0, loss = +q.loss || 0, fr = +q.freezes || 0;
    if (rtt > 400 || loss > 0.08 || fr > 3) return 'bad';
    if (rtt > 200 || loss > 0.02 || fr > 1) return 'mid';
    return 'good';
  }
  // Empfangsqualitaet ueber ein gleitendes Fenster (Analyse 1.11.: das 3-s-Fenster machte aus einem einzigen Freeze 20/min
  // und damit sofort Rot). add(now, m) je Messung (alle ~3 s) mit den Zuwaechsen seit der letzten: m = {rtt ms|null,
  // lost, recv (Pakete), fz (Freezes), dt (ms)}. Bewertet werden Verlust und Freezes je Minute ueber die letzten WIN ms
  // (bzw. die bisherige Anrufdauer, wenn kuerzer) und der Median der RTT im Fenster - Schwellen wie quality().
  // Hysterese: die Anzeige wechselt erst, wenn zwei Messungen in Folge auf derselben Seite liegen (schlechter: auf die
  // bessere der beiden, besser: auf die schlechtere der beiden) - so ist Gelb auf dem Weg nach oben und unten erreichbar.
  var SEV = { good: 0, mid: 1, bad: 2 }, LV = ['good', 'mid', 'bad'];
  function hyst(shown, a, b) {
    var s = SEV[shown] || 0, x = SEV[a], y = SEV[b];
    if (x === undefined || y === undefined) return shown || 'good';
    if (x > s && y > s) return LV[Math.min(x, y)];
    if (x < s && y < s) return LV[Math.max(x, y)];
    return shown || 'good';
  }
  function QualityWin(win) { this.win = win || 30000; this.e = []; this.raw = []; this.q = 'good'; this.net = null; }
  QualityWin.prototype.add = function (now, m) {
    m = m || {};
    var dt = Math.max(0, +m.dt || 0);
    if (dt > 0) this.e.push({ t: now, dt: dt, rtt: m.rtt == null ? null : +m.rtt, lost: Math.max(0, +m.lost || 0), recv: Math.max(0, +m.recv || 0), fz: Math.max(0, +m.fz || 0) });
    var self = this;
    // Messung zaehlt, solange sie (ganz) im Fenster liegt
    this.e = this.e.filter(function (x) { return now - (x.t - x.dt) <= self.win + 500; });
    var lost = 0, recv = 0, fz = 0, span = 0, rtts = [];
    this.e.forEach(function (x) { lost += x.lost; recv += x.recv; fz += x.fz; span += x.dt; if (x.rtt != null && isFinite(x.rtt)) rtts.push(x.rtt); });
    if (!this.e.length) return this.q;
    var mins = Math.max(1000, Math.min(this.win, span)) / 60000;
    this.net = { rtt: rtts.length ? Math.round(median(rtts)) : null, loss: lost + recv > 0 ? Math.round(lost / (lost + recv) * 1000) / 1000 : 0,
                 freezes: Math.round(fz / mins * 10) / 10, win: Math.round(Math.min(this.win, span) / 1000) };
    var r = quality(this.net);
    this.raw.push(r); if (this.raw.length > 2) this.raw.shift();
    if (this.raw.length === 2) this.q = hyst(this.q, this.raw[0], this.raw[1]);
    return this.q;
  };
  function pathName(p) { return p === 'udp' ? 'UDP' : p === 'turn' ? 'TLS' : p === 'tcp' ? 'TCP' : p === 'ws' ? 'WS' : ''; }

  // --- 2.5 A3: Medien-Tunnel der Mac-Huelle (Vertrag A3 Punkt 8, wie HornTunnelLogic.bend der Apps) -------------------------
  // Passiven ICE-TCP-Kandidaten (host) des Knotens im Antwort-SDP auf 127.0.0.1:<Tunnelport> biegen - libwebrtc verbindet
  // sich dann aktiv mit dem lokalen Lauscher der Huelle. Nur der erste passive TCP-Kandidat bleibt (gebogen), weitere fallen
  // weg (sonst mehrere lokale Verbindungen fuer dieselbe Leitung); andere Zeilen unveraendert.
  function bend(sdp, port) {
    var done = false, out = [];
    String(sdp || '').split('\r\n').forEach(function (l) {
      if (!isPassiveTcp(l)) { out.push(l); return; }
      if (done) return;
      var f = l.split(' '); f[4] = '127.0.0.1'; f[5] = String(port); done = true;
      out.push(f.join(' '));
    });
    return out.join('\r\n');
  }
  function isPassiveTcp(l) {
    if (l.indexOf('a=candidate:') !== 0) return false;
    var f = l.split(' '), i = f.indexOf('tcptype');
    return f.length >= 8 && f[2].toLowerCase() === 'tcp' && f[6] === 'typ' && f[7] === 'host' && i > 0 && f[i + 1] === 'passive';
  }
  // Enthaelt die Antwort einen biegbaren Kandidaten? (sonst kann der Tunnel-Weg nicht gehen)
  function bendable(sdp) { return String(sdp || '').split('\r\n').some(isPassiveTcp); }
  // Wegwahl mit Tunnel (Vertrag S5, wie HornLogic.ways der Apps) - nur, wenn die Huelle den Tunnel anbietet (sonst bleibt
  // calls.js beim bisherigen Weg UDP -> TCP -> TLS). race = gleichzeitig ("Happy Eyeballs": UDP zuerst, der Tunnel nach
  // K.WS_HEAD_* ms bzw. sofort, wenn UDP vorher scheitert), then = danach der Reihe nach.
  // - Tunnel-Betrieb (ws, ohne tcp und tls): UDP (wenn angeboten und die Probe antwortet) und Tunnel parallel
  // - ws neben tcp/tls (Ein Port, eigener Name): bisherige Reihenfolge, der Tunnel als letzter Weg
  function ways(c, udp) {
    var tcp = c.tcp !== false, tls = c.tls !== false, ws = c.ws === true, u = udp ? ['udp'] : [];
    if (ws && !tcp && !tls) return { race: u.concat(['ws']), then: [] };
    var t = [];
    if (tcp) t.push('tcp');
    if (tls || (!tcp && !ws)) t.push('turn');
    if (ws) t.push('ws');
    return { race: u, then: t };
  }
  // Weg bei UDP-Verlust im Anruf: ICE-TCP, wenn angeboten, sonst der Tunnel (tun = Huelle bietet ihn an), sonst TLS
  function streamPath(c, tun) { return c.tcp !== false ? 'tcp' : tun && c.ws === true ? 'ws' : 'turn'; }
  K.WS_HEAD_UDP = 600;                // UDP-Vorsprung im Wettlauf: Probe beantwortet (sauberer Aufbau ~0,3 s) ...
  K.WS_HEAD_UDP_MAYBE = 250;          // ... bzw. unklar

  // --- Senderate auf TCP/TLS (A1, Labor 2.11.) ------------------------------------------------------------------------------
  // Ueber TCP/TLS sieht WebRTC keinen Verlust: Neuuebertragungen kommen als Schuebe, und ein zu grosser Sendestrom staut sich
  // in der TCP-Sendewarteschlange (RTT 5-12 s beim Bildschirmteilen). Darum hier harte Obergrenzen je Weg und eine Stufe
  // 0..3, die aus der RTT (Abstand zum Grundwert = kleinste RTT der letzten 2 min) mit Hysterese folgt. UDP bleibt bei GCC
  // (Stufe 0, alte Regeln). Werte in kbit/s; mH/screenH = hoechste Bildhoehe (kurze Seite) der Schicht m bzw. des Bildschirms.
  K.TX = {
    tcp: { l: 150, m: 600, mH: 720, screen: 900, screenFps: 8, screenH: 1080 },
    turn: { l: 120, m: 450, mH: 540, screen: 600, screenFps: 5, screenH: 720 }
  };
  K.TX.ws = K.TX.tcp;                 // 2.5 A3: Tunnel der Mac-Huelle = ICE-TCP (Vertrag 11: TX-Werte wie TCP)
  K.TX_F = [1, 0.6, 0.4, 0.25];       // Faktor je Stufe auf m und Bildschirm
  K.TX_FPS = [0, 5, 3, 2];            // Bildschirm hoechstens so viele Bilder/s je Stufe (0 = Wert des Wegs)
  K.RTT_ABS = 120;                    // Stau: RTT mindestens 120 ms ...
  K.RTT_REL = 0.5;                    // ... und 50 % ueber dem Grundwert
  K.RTT_HUGE = 1000;                  // ab 1 s ueber der kleinsten sofort (ohne zweite Messung)
  K.RTT_OK = 60;                      // frei: hoechstens 60 ms ueber der kleinsten
  K.TX_BAD_N = 2;                     // Stau in 2 Messungen in Folge (Messung alle ~3 s)
  K.TX_HOLD = 6000;                   // zwischen zwei Stufen nach unten mindestens 6 s (die Warteschlange muss sich leeren)
  K.TX_UP = 15000;                    // frei fuer 15 s -> eine Stufe zurueck ...
  K.TX_UP_MAX = 120000;               // ... nach erneutem Stau kurz danach doppelt so lange, hoechstens 2 min
  K.TX_RETRY = 30000;                 // Stau innerhalb von 30 s nach einem Schritt nach oben = Fehlversuch
  K.TX_BASE_WIN = 120000;             // Grundwert = kleinste RTT der letzten 2 min ...
  K.TX_BASE_BUCKET = 10000;           // ... gehalten in Eimern zu 10 s (wie die Apps, Pruefung A1)
  // Der Grundwert ist nicht die kleinste RTT seit Beginn: nach einem dauerhaften Routenwechsel (z. B. 20 -> 180 ms ohne Stau)
  // bliebe sonst Stufe 3 fuer immer bzw. im Band 60..120 ms ueber dem alten Grundwert jede Stufe haengen. Haelt ein echter
  // Stau laenger als das Fenster an, steigt der Grundwert mit; der Regler probiert dann eine Stufe hoeher (Stau -> wieder
  // runter, mit verdoppelter Wartezeit) - ein langsames Nachfassen, kein Pendeln im Messtakt.
  function TxGov(path) {
    this.path = path || ''; this.level = 0; this.base = Infinity; this.bad = 0; this.okSince = 0;
    this.downAt = -Infinity; this.upAt = -Infinity; this.upWait = K.TX_UP; this.last = null;
    this.mins = [];                   // [Eimer-Beginn, kleinste RTT im Eimer], aelteste zuerst
  }
  TxGov.prototype.baseAt = function (now, rtt) {
    var b = now - (((now % K.TX_BASE_BUCKET) + K.TX_BASE_BUCKET) % K.TX_BASE_BUCKET), m = this.mins, last = m[m.length - 1], i, v;
    if (last && last[0] === b) last[1] = Math.min(last[1], rtt); else m.push([b, rtt]);
    // ein Eimer faellt weg, wenn er ganz aelter als das Fenster ist
    while (m.length > 1 && m[0][0] + K.TX_BASE_BUCKET <= now - K.TX_BASE_WIN) m.shift();
    for (v = Infinity, i = 0; i < m.length; i++) if (m[i][1] < v) v = m[i][1];
    return v;
  };
  // Eine Messung (rtt in ms, null = keine). -> {from, to, rtt, base} bei Wechsel der Stufe, sonst null
  TxGov.prototype.add = function (now, rtt) {
    if (this.path === 'udp' || rtt == null || !isFinite(rtt) || rtt <= 0) return null;
    this.base = this.baseAt(now, rtt);
    var q = rtt - this.base, from = this.level;
    this.last = { rtt: Math.round(rtt), base: Math.round(this.base) };
    if (q >= K.RTT_HUGE || (q >= K.RTT_ABS && q >= this.base * K.RTT_REL)) {
      this.bad++; this.okSince = 0;
      if (this.level < 3 && now - this.downAt >= K.TX_HOLD && (this.bad >= K.TX_BAD_N || q >= K.RTT_HUGE)) {
        if (now - this.upAt < K.TX_RETRY) this.upWait = Math.min(K.TX_UP_MAX, this.upWait * 2);
        this.level++; this.downAt = now; this.bad = 0;
      }
    } else if (q <= K.RTT_OK) {
      this.bad = 0;
      if (!this.okSince) this.okSince = now;
      if (now - this.upAt >= 4 * K.TX_UP_MAX && now - this.downAt >= 4 * K.TX_UP_MAX) this.upWait = K.TX_UP;   // lange ruhig
      if (this.level > 0 && now - this.okSince >= this.upWait && now - this.downAt >= this.upWait) {
        this.level--; this.upAt = now; this.okSince = now;
      }
    } else { this.bad = 0; this.okSince = 0; }
    return this.level !== from ? { from: from, to: this.level, rtt: this.last.rtt, base: this.last.base } : null;
  };
  function r2(x) { return Math.round(x * 100) / 100; }
  // kurze Seite aus Hoehe und Breite (0/fehlend = unbekannt; ohne Breite zaehlt die Hoehe)
  function shortSide(h, w) { h = +h || 0; w = +w || 0; return h > 0 && w > 0 ? Math.min(h, w) : h; }
  // Sende-Parameter fuer die Bild-Leitung eines Knotenbeins. o = {others (andere am Knoten), share (ich teile), h/w (Hoehe/Breite
  // der Kamera), sh/sw (Hoehe/Breite des Bildschirms), rids ([l, m(, h)])}; die Deckel gelten fuer die kurze Seite (Hochkant
  // zaehlt die Breite, wie die Apps) -> {cam: {rid: {active, maxBitrate?, scaleResolutionDownBy?}},
  // screen: {maxBitrate, maxFramerate, scaleResolutionDownBy} | null}. Werte in bit/s.
  // UDP: wie bisher (Bughunt P03): allein nichts, zu zweit ohne l, Raten aus dem Angebot.
  // TCP/TLS: l bleibt auch zu zweit an - nur so kann der Sender bei knapper Rate auf l ausweichen (der Browser pausiert dann
  // m) und der Knoten l weiterreichen; m gedeckelt und ab Stufe 2 (bzw. beim Teilen) aus; Bildschirm gedeckelt.
  function txPlan(path, level, o) {
    o = o || {};
    var others = +o.others || 0, rids = o.rids || ['l', 'm'], cam = {}, i;
    level = Math.max(0, Math.min(3, +level || 0));
    var c = K.TX[path];
    if (!c) {
      for (i = 0; i < rids.length; i++) cam[rids[i]] = { active: others > 0 && !(others === 1 && rids.length > 1 && rids[i] === 'l') };
      return { cam: cam, screen: null };
    }
    var f = K.TX_F[level], ch = shortSide(o.h, o.w), sh = shortSide(o.sh, o.sw);
    for (i = 0; i < rids.length; i++) {
      var r = rids[i];
      if (r === 'l') cam.l = { active: others > 0, maxBitrate: Math.round(c.l * (level >= 3 ? 0.7 : 1)) * 1000 };
      else if (r === 'm') {
        cam.m = { active: others > 0 && level < 2 && !o.share, maxBitrate: Math.round(c.m * f) * 1000,
                  scaleResolutionDownBy: ch > c.mH ? r2(ch / c.mH) : 1 };
      } else cam[r] = { active: false };              // h gibt es auf TCP nicht
    }
    var fps = K.TX_FPS[level] ? Math.min(c.screenFps, K.TX_FPS[level]) : c.screenFps;
    var sc = sh > c.screenH ? sh / c.screenH : 1;
    if (level >= 3) sc *= 1.5;
    return { cam: cam, screen: { maxBitrate: Math.round(c.screen * f) * 1000, maxFramerate: fps, scaleResolutionDownBy: r2(Math.max(1, sc)) } };
  }

  // Horn-Fix: Wiederaufbau nach Knotenverlust (Web; iOS/Android gleiche Regeln). Nie Rueckfall auf direkt.
  // Backoff 1/2/4/8/15 s (+-20 % Zufall), Retry-After (429) hat Vorrang, Aufgabe nach 120 s ohne Erfolg. Erfolg zaehlt erst,
  // wenn Daten kommen (rx); ein Verlust < 10 s nach dem Uebernehmen ist ein Fehlversuch derselben Folge.
  // NET_MS (2.5, Bug 2157): Scheitert ein Versuch schon am Netz des Geraets (fetch ohne Antwort, z. B. waehrend eines
  // Netzwechsels WLAN <-> LTE), wartet der naechste hoechstens so lange - der Backoff schont den Server, der hier gar nicht
  // gefragt wurde. Bis 2.5 lagen nach einem Netzwechsel so 1 + 2 + 4 s Backoff zwischen den Versuchen (Labor: je Wechsel
  // 9,9-10,9 s bis die Bilder wieder frisch waren). Die 2-min-Frist und der Rueckfall nach 30 s gelten unveraendert.
  var RC = { STEPS: [1000, 2000, 4000, 8000, 15000], JITTER: 0.2, MAX_MS: 120000, EARLY_MS: 10000, DIRECT_MS: 30000, DIRECT_AGAIN_MS: 15000,
             NET_MS: 1000 };
  function Reconnect() { this.t0 = null; this.n = 0; this.adoptAt = 0; this.rxOk = true; }
  // Verbindung weg -> true: neue Folge, sofort versuchen; false: Fehlversuch der laufenden Folge (fail() plant).
  // Stabil war die Verbindung, wenn Daten kamen und sie mindestens EARLY_MS hielt (bzw. nie ueber hier aufgebaut wurde).
  Reconnect.prototype.lost = function (now) {
    var stable = this.rxOk && (!this.adoptAt || now - this.adoptAt >= RC.EARLY_MS);
    this.rxOk = false; this.adoptAt = 0;
    if (stable) { this.t0 = now; this.n = 0; this.directNext = 0; this.noDirect = false; return true; }
    if (this.t0 === null) this.t0 = now;
    return false;
  };
  // Versuch gescheitert -> { wait, n } bzw. { giveUp }. retryMs: Retry-After des Servers (ms, 0 = keiner), rnd in [0, 1),
  // net: der Versuch kam nicht bis zum Server (Netz des Geraets) - hoechstens NET_MS bis zum naechsten
  Reconnect.prototype.fail = function (now, retryMs, rnd, net) {
    this.rxOk = false;
    if (this.t0 === null) this.t0 = now;
    if (now - this.t0 >= RC.MAX_MS) return { giveUp: true };
    // nach 30 s ohne Knoten: direkt versuchen (der Server prueft; abgelehnt -> weiter ueber den Knoten, erneut nach 15 s)
    if (!this.noDirect && now - this.t0 >= RC.DIRECT_MS && now >= (this.directNext || 0)) {
      this.directNext = now + RC.DIRECT_AGAIN_MS;
      return { direct: true, n: this.n };
    }
    var base = RC.STEPS[Math.min(this.n, RC.STEPS.length - 1)];
    if (net && base > RC.NET_MS) base = RC.NET_MS;
    if (!net) this.n++;                                // am Netz gescheitert: keine Stufe weiter
    var r = typeof rnd === 'number' ? rnd : Math.random();
    var w = Math.round(base * (1 - RC.JITTER + 2 * RC.JITTER * r));
    if (retryMs > w) w = retryMs;
    if (now + w - this.t0 > RC.MAX_MS) w = Math.max(0, this.t0 + RC.MAX_MS - now);   // letzter Versuch an der Grenze
    return { wait: w, n: this.n };
  };
  // Server lehnt direkt ab: limit/fed = kein Direkt-Weg (nur noch Knoten bis zur 2-min-Grenze), node_ready = spaeter erneut
  Reconnect.prototype.directRefused = function (why) { if (why === 'limit' || why === 'fed') this.noDirect = true; };
  Reconnect.prototype.adopted = function (now) { this.adoptAt = now; };
  // Daten empfangen (rx > 0). Backoff und 2-min-Frist setzt erst ein Verlust nach >= EARLY_MS zurueck (lost)
  Reconnect.prototype.rx = function () { this.rxOk = true; };
  Reconnect.prototype.active = function () { return !this.rxOk; };
  // Kandidaten fuer den Wiederaufbau: andere Knoten bevorzugen, sonst wieder der verlorene (nie leer, wenn es ihn gibt)
  function reconnectList(list, lostNode) {
    var other = (list || []).filter(function (c) { return c.node !== lostNode; });
    return other.length ? other.concat((list || []).filter(function (c) { return c.node === lostNode; })) : (list || []);
  }
  // Retry-After eines Fehlers (429 der Kandidaten-Abfrage) in ms, sonst 0
  function retryAfterMs(e) {
    if (!e || e.status !== 429) return 0;
    var s = e.data && typeof e.data.retry_after === 'number' ? e.data.retry_after : 0;
    return Math.max(1, Math.min(300, s || 5)) * 1000;
  }

  // 2437: 429 (Ratenbegrenzung) auf POST /signal - fkey/state spaeter erneut senden, statt still zu verlieren. Gleiche Regeln wie
  // die Apps (SignalBundle/CallRoom): nur fkey/state, Wartezeit retry_after (Sekunden, Body), sonst 1/2/4 s, geklammert auf
  // 0,5-10 s plus bis 25 % Streuung, hoechstens RATE.MAX Wiederholungen, je Ziel nur der neueste Body.
  var RATE = { MAX: 3, MIN_MS: 500, MAX_MS: 10000 };
  // retry_after (Sekunden) eines 429-Fehlers (e.status, e.data = Body); null = fehlt oder ungueltig
  function rateRetryAfter(e) {
    if (!e || e.status !== 429 || !e.data) return null;
    var v = e.data.retry_after;
    return typeof v === 'number' && isFinite(v) && v > 0 ? v : null;
  }
  // Wartezeit in ms vor der naechsten Wiederholung; null = keine mehr. attempt = bisherige Wiederholungen (0 = erste).
  function rateDelay(retryAfter, attempt, jitter) {
    if (!(attempt >= 0) || attempt >= RATE.MAX) return null;
    var base = retryAfter != null ? retryAfter * 1000 : 1000 * Math.pow(2, attempt);
    base = Math.min(RATE.MAX_MS, Math.max(RATE.MIN_MS, base));
    var j = Math.min(1, Math.max(0, +jitter || 0));
    return Math.floor(base * (1 + 0.25 * j));
  }
  // 2777 (Server-Schalter mfa_strict): Admin verlangt einen zweiten Faktor, das Konto hat keinen - 403 code
  // mfa_setup_required. Nie wiederholen: die Warteschlange haelt an (RateQueue.halt), die Seite geht zur Einrichtung.
  var MFA_CODE = 'mfa_setup_required';
  function mfaBlocked(e) {
    return !!(e && e.status === 403 && ((e.data && e.data.code) || e.code) === MFA_CODE);
  }
  // Entscheidung nach einem Fehler auf POST /signal: Wartezeit in ms bis zur Wiederholung oder null (nie: 403
  // mfa_setup_required und alles ausser 429; sonst rateDelay mit retry_after)
  function rateStep(e, attempt, jitter) {
    if (!e || mfaBlocked(e) || e.status !== 429) return null;
    return rateDelay(rateRetryAfter(e), attempt, jitter);
  }
  // Nur Schluessel (fkey) und Zustand (state) lohnen eine Wiederholung; bodies = {ziel: JSON-Text}
  function resendable(bodies) {
    var out = {};
    Object.keys(bodies || {}).forEach(function (d) {
      var t = null;
      try { var o = JSON.parse(bodies[d]); t = o && typeof o === 'object' ? o.t : null; } catch (e) { t = null; }
      if (t === 'fkey' || t === 'state') out[d] = bodies[d];
    });
    return out;
  }
  // Wartende (wegen 429 zurueckgestellte) Bodies je Ziel UND Art (fkey/state): eine neuere Sendung derselben Art an dasselbe
  // Ziel ersetzt die wartende (ein fkey-ack oder state verdraengt kein wartendes fkey). supersede(bodies) vor jeder frischen
  // Sendung liefert deren Marke; park(bodies, since) stellt nichts zurueck, wenn seit dieser Marke schon eine neuere Sendung
  // derselben Art an dieses Ziel ging (spaete 429 - sonst ueberschriebe der alte Schluessel den neueren). due liefert nach der
  // Wartezeit nur, was nicht ersetzt wurde, der Anruf noch laeuft (active) und das Ziel noch in der Liste steht (live) und
  // nicht das eigene Geraet ist. Gleich wie die Apps (SignalBundle.RateQueue / CallRoomLogic).
  function rateKind(b) {
    try { var o = JSON.parse(b); return o && typeof o === 'object' && (o.t === 'fkey' || o.t === 'state') ? o.t : null; } catch (e) { return null; }
  }
  function RateQueue() { this.m = Object.create(null); this.last = Object.create(null); this.n = 0; }
  RateQueue.prototype.park = function (bodies, since) {
    var t = ++this.n, m = this.m, last = this.last;
    if (this.off) return t;
    since = +since || 0;
    Object.keys(bodies || {}).forEach(function (d) {
      var k = rateKind(bodies[d]); if (!k) return;
      var key = d + '\n' + k;
      if ((last[key] || 0) <= since) m[key] = { d: d, body: bodies[d], token: t };
    });
    return t;
  };
  RateQueue.prototype.supersede = function (bodies) {
    var t = ++this.n, m = this.m, last = this.last;
    Object.keys(bodies || {}).forEach(function (d) {
      var k = rateKind(bodies[d]); if (!k) return;
      var key = d + '\n' + k;
      delete m[key]; last[key] = t;
    });
    return t;
  };
  RateQueue.prototype.due = function (token, live, here, active) {
    var m = this.m, out = {};
    if (this.off) return out;
    Object.keys(m).forEach(function (key) {
      var x = m[key]; if (x.token !== token) return;
      if (active && live.indexOf(x.d) >= 0 && x.d !== here) out[x.d] = x.body;
      delete m[key];
    });
    return out;
  };
  RateQueue.prototype.clear = function () { this.m = Object.create(null); this.last = Object.create(null); };
  // 2777: zweiter Faktor verlangt - nichts mehr zurueckstellen und nichts mehr faellig (bis die Seite neu geladen ist)
  RateQueue.prototype.halt = function () { this.off = true; this.clear(); };

  // 2441 (Entscheidung 30.11.): Antworten auf Nachforderungen (fkey-ack ok:false) - der Sender sammelt sie RESEND.MS plus
  // Streuung 0 ... RESEND.JIT ms und schickt den neuesten Schluessel an alle Anfragenden in EINER Anfrage (100 Empfaenger,
  // die ihn gleichzeitig verlieren, kosten eine Anfrage statt 100). Je Empfaenger hoechstens eine Antwort je RESEND.EVERY:
  // ein kaputter oder boeser Empfaenger erzwingt so keinen Strom von fkey (der Empfaenger selbst fragt hoechstens alle 5 s).
  // add(d, now, rnd) -> Wartezeit in ms, wenn jetzt ein Termin noetig ist; 0 = schon vorgemerkt; null = zu frueh, verworfen.
  // take(now) -> Liste der Anfragenden (merkt die Antwortzeit). Vertrag docs/HORN-E2E.md §4 (die Apps ziehen nach, Bugs-DB 2784).
  var RESEND = { MS: 250, JIT: 250, EVERY: 2000 };
  function ResendQueue() { this.q = Object.create(null); this.at = Object.create(null); this.due = false; }
  ResendQueue.prototype.add = function (d, now, rnd) {
    if (typeof d !== 'string' || !d) return null;
    if (this.at[d] !== undefined && now - this.at[d] < RESEND.EVERY) return null;
    this.q[d] = true;
    if (this.due) return 0;
    this.due = true;
    return RESEND.MS + Math.floor(Math.min(0.999, Math.max(0, +(rnd ? rnd() : Math.random()) || 0)) * RESEND.JIT);
  };
  ResendQueue.prototype.take = function (now) {
    var out = Object.keys(this.q), at = this.at;
    out.forEach(function (d) { at[d] = now; });
    this.q = Object.create(null); this.due = false;
    return out;
  };

  // 2.5 Y (Pruefer pruef-yg F2): die Probe des schnellen UDP-Beitritts (hornStart "join", UDP sofort, Probe parallel)
  // gehoert zu genau einem Knoten. Ein Wiederaufbau binnen der Probezeit (anderer Knoten, noch ohne eigene Messung) nimmt
  // sie nicht - sonst setzte die fremde Probe die UDP-Frist auf 0 (UDP sofort aufgegeben) bzw. liesse auf sie warten.
  function fastProbe(f, node) { return f && f.node === node ? f.p : null; }

  // Bugs-DB 2202 (Flattern unter CPU-Last): gleiches Mass fuer alle Kandidaten - der aktuelle Knoten zaehlt mit derselben
  // frischen Probe wie die anderen (fresh = Messung dieser Runde), nur ohne sie mit den eigenen WebSocket-Pings (own).
  // Vorher: eigene 10 WS-Pings (unter CPU-Last aufgeblaeht) gegen frische 5-Ping-Proben der anderen.
  function curRtts(fresh, own) {
    return fresh && fresh.ok && fresh.rtts && fresh.rtts.length >= K.MIN_PINGS ? fresh.rtts : (own && own.length ? own : (fresh && fresh.rtts) || []);
  }
  // Kein "besser"-Wechsel, solange die CPU-Grenze gilt bzw. bis CPU_HOLD nach der letzten Meldung (cpuAt in ms, now in ms)
  function cpuHold(cpuAt, now) { return !!cpuAt && now - cpuAt < K.CPU_HOLD; }

  // 2.6 (Bugs-DB 2263, docs/APP-API.md "Reservierte Typen dtmf und svc-join"): Typ eines entsiegelten Signal-Bodys je Weg.
  // Bekannt ist nur, was der Weg auswertet - Mesh (static/calls.js handle()): offer/answer/ice/state/bye; Knoten
  // (hornSig()): fkey/fkey-ack/state, dazu offer/answer/ice fuer den Rueckfall auf direkt (horn_direct1). Alles andere -
  // auch die reservierten dtmf und svc-join, ein fehlendes oder nicht-textuelles t - ist 'unknown': still verwerfen (kein
  // Fehler, keine Anzeige, kein Zustand, kein bye). Unbekannte Zusatzfelder aendern nichts. Ohne ctx: beide Wege zusammen.
  // Vektoren: tests/call_signal_reserved.json (tests/horn_logik.js). calls.js fuehrt SIG.mesh als eigene Liste (horn.js
  // wird nur im Knoten-Anruf geladen) - horn_logik.js prueft, dass beide gleich sind.
  var SIG = { mesh: ['offer', 'answer', 'ice', 'state', 'bye'], horn: ['fkey', 'fkey-ack', 'state', 'offer', 'answer', 'ice'] };
  function sigKind(b, ctx) {
    var t = b && typeof b === 'object' && !Array.isArray(b) ? b.t : null;
    var known = SIG[ctx] || SIG.mesh.concat(SIG.horn);
    return typeof t === 'string' && known.indexOf(t) >= 0 ? t : 'unknown';
  }

  var api = { K: K, median: median, jitter: jitter, loadMs: loadMs, score: score, scoreSure: scoreSure, rank: rank, better: better, back: back, backBetter: backBetter, Switcher: Switcher,
              closeOld: closeOld, cols: cols, tiles: tiles, lastN: lastN, quality: quality, hyst: hyst, QualityWin: QualityWin, pathName: pathName, bend: bend, bendable: bendable, ways: ways, streamPath: streamPath,
              TxGov: TxGov, txPlan: txPlan, RC: RC, Reconnect: Reconnect, reconnectList: reconnectList, retryAfterMs: retryAfterMs,
              fastProbe: fastProbe, curRtts: curRtts, cpuHold: cpuHold, SIG: SIG, sigKind: sigKind,
              RATE: RATE, rateRetryAfter: rateRetryAfter, rateDelay: rateDelay, resendable: resendable, RateQueue: RateQueue,
              MFA_CODE: MFA_CODE, mfaBlocked: mfaBlocked, rateStep: rateStep,
              RESEND: RESEND, ResendQueue: ResendQueue };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SagaHorn = api;
})(typeof self !== 'undefined' ? self : this);
