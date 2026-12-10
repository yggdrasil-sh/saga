// Bugs-DB 3384: Medien im Testbrowser (Chromium von Playwright, ohne Tonkarte).
//
//   const { MEDIEN_ARGS, haengerDump } = require('./lib/medien');
//   chromium.launch({ ..., args: [...MEDIEN_ARGS, '--unsafely-treat-insecure-origin-as-secure=' + origin, ...] });
//   await haengerDump(dir, 'name');              // nur Linux: Threads aller Browser-Prozesse (+ gdb, falls vorhanden)
'use strict';
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');

// Kamera und Mikrofon aus der Fake-Quelle von Chromium ohne Rueckfrage, Ton-Ausgabe ohne Geraet: --disable-audio-output
// laesst den Ton-Dienst den FakeAudioManager nehmen (kein PulseAudio/ALSA/PipeWire). Ohne den Schalter versucht er auf dem
// Testrechner PulseAudio, faellt auf ALSA zurueck (Standardgeraet = PipeWire-Plugin ohne Server, PcmOpen scheitert) - und
// in ~3 % der Laeufe von browser_klingeln.js stand der Ton-Dienst: getUserMedia kam im ganzen Browser nie zurueck, der
// Anruf startete nicht, new AudioContext() blockierte die Seite 20 s (dasselbe Bild wie bei einem angehaltenen Ton-Dienst).
// Mit dem Schalter 0 von 108 Laeufen rot (vorher 4 von 147; Kontrolllaeufe ohne Schalter am selben Tag aber ebenfalls gruen, Wirkung also nur am Mechanismus belegt). AudioContext, <audio>, WebRTC-Ton und
// --use-file-for-fake-audio-capture laufen weiter (Takt aus der Fake-Ausgabe; Abtastrate 44,1 statt 48 kHz).
const MEDIEN_ARGS = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--disable-audio-output'];

// Zustand aller Prozesse des Browsers in eine Datei schreiben (Prozessart, je Thread Name/wchan/Systemaufruf, bei gdb die
// Stapel des Ton-Dienstes und des Browser-Prozesses) - zeigt, worin getUserMedia haengt. Gibt den Dateipfad zurueck.
async function haengerDump(dir, name) {
  try {
    // Playwright startet Chromium als Kind dieses Node-Prozesses (Browser hat kein process()): alle Nachfahren nehmen
    if (process.platform !== 'linux' || !dir) return '';
    const ppid = {}; for (const d of fs.readdirSync('/proc')) if (/^\d+$/.test(d)) {
      try { const s = fs.readFileSync('/proc/' + d + '/stat', 'utf8'); ppid[d] = s.slice(s.lastIndexOf(')') + 2).split(' ')[1]; } catch (e) { /* weg */ }
    }
    const all = [String(process.pid)]; for (let i = 0; i < all.length; i++) for (const [c, p] of Object.entries(ppid)) if (p === all[i]) all.push(c);
    const rd = f => { try { return fs.readFileSync(f, 'utf8').trim(); } catch (e) { return '?'; } };
    const out = ['env DBUS_SESSION_BUS_ADDRESS=' + (process.env.DBUS_SESSION_BUS_ADDRESS || '-') + ' XDG_RUNTIME_DIR=' + (process.env.XDG_RUNTIME_DIR || '-'),
      'mounts: ' + rd('/proc/self/mounts').split('\n').filter(l => /\/run\/user|fuse/.test(l)).join(' | ')], gdbFor = [];
    for (const pid of all) {
      // Chromium schreibt seinen Prozesstitel um (Schalter mit Leerzeichen statt NUL getrennt)
      const cmd = rd('/proc/' + pid + '/cmdline').replace(/\0/g, ' '), isChrome = /chrom/i.test(cmd) && pid !== String(process.pid),
        typ = isChrome ? ((cmd.match(/--type=(\S+)/) || [])[1] || 'browser') : 'kein-chrome', sub = (cmd.match(/--utility-sub-type=(\S+)/) || [])[1] || '';
      out.push('== ' + pid + ' ' + typ + (sub ? ' ' + sub : '') + ' ' + cmd.slice(0, 80));
      let tasks = []; try { tasks = fs.readdirSync('/proc/' + pid + '/task'); } catch (e) { /* weg */ }
      for (const t of tasks) out.push('  ' + t + ' ' + rd(`/proc/${pid}/task/${t}/comm`).padEnd(16) + ' wchan=' + rd(`/proc/${pid}/task/${t}/wchan`) +
        ' sys=' + rd(`/proc/${pid}/task/${t}/syscall`).split(' ')[0]);
      if (isChrome && (typ === 'browser' || /audio/i.test(sub))) gdbFor.push(pid);
    }
    for (const pid of gdbFor) {
      try {
        out.push('== gdb ' + pid, execFileSync('gdb', ['-p', pid, '-batch', '-ex', 'thread apply all bt 30'], { timeout: 60000, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));
      } catch (e) { out.push('gdb ' + pid + ': ' + String(e.stdout || e.message || e).slice(0, 20000)); }
    }
    fs.mkdirSync(dir, { recursive: true });
    const f = path.join(dir, name + '-' + Date.now() + '.txt'); fs.writeFileSync(f, out.join('\n') + '\n');
    return f;
  } catch (e) { return 'dump: ' + e; }
}

module.exports = { MEDIEN_ARGS, haengerDump };
