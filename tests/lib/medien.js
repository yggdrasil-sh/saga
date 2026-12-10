// Bugs-DB 3384: Medien im Testbrowser (Chromium von Playwright, ohne Tonkarte).
//
//   const { MEDIEN_ARGS, haengerDump } = require('./lib/medien');
//   chromium.launch({ ..., args: [...MEDIEN_ARGS, '--unsafely-treat-insecure-origin-as-secure=' + origin, ...] });
//   await haengerDump(browser, dir, 'name');     // nur Linux: Threads aller Browser-Prozesse (+ gdb, falls vorhanden)
'use strict';
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');

// Kamera und Mikrofon aus der Fake-Quelle von Chromium ohne Rueckfrage, Ton-Ausgabe ohne Geraet: --disable-audio-output
// laesst den Ton-Dienst den FakeAudioManager nehmen (kein PulseAudio/ALSA/PipeWire). Ohne den Schalter versucht er auf dem
// Testrechner PulseAudio, faellt auf ALSA zurueck (Standardgeraet = PipeWire-Plugin ohne Server, "PcmOpen ... Host is down")
// und blieb in ~3 % der Laeufe ganz haengen: getUserMedia kam im ganzen Browser nicht mehr zurueck, der Anruf startete nie.
// AudioContext, <audio>, WebRTC-Ton und --use-file-for-fake-audio-capture laufen unveraendert (Takt aus der Fake-Ausgabe).
const MEDIEN_ARGS = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--disable-audio-output'];

// Zustand aller Prozesse des Browsers in eine Datei schreiben (Prozessart, je Thread Name/wchan/Systemaufruf, bei gdb die
// Stapel des Ton-Dienstes und des Browser-Prozesses) - zeigt, worin getUserMedia haengt. Gibt den Dateipfad zurueck.
async function haengerDump(browser, dir, name) {
  try {
    const proc = browser.process && browser.process(); if (!proc || process.platform !== 'linux' || !dir) return '';
    const ppid = {}; for (const d of fs.readdirSync('/proc')) if (/^\d+$/.test(d)) {
      try { const s = fs.readFileSync('/proc/' + d + '/stat', 'utf8'); ppid[d] = s.slice(s.lastIndexOf(')') + 2).split(' ')[1]; } catch (e) { /* weg */ }
    }
    const all = [String(proc.pid)]; for (let i = 0; i < all.length; i++) for (const [c, p] of Object.entries(ppid)) if (p === all[i]) all.push(c);
    const rd = f => { try { return fs.readFileSync(f, 'utf8').trim(); } catch (e) { return '?'; } };
    const out = ['env DBUS_SESSION_BUS_ADDRESS=' + (process.env.DBUS_SESSION_BUS_ADDRESS || '-') + ' XDG_RUNTIME_DIR=' + (process.env.XDG_RUNTIME_DIR || '-'),
      'mounts: ' + rd('/proc/self/mounts').split('\n').filter(l => /\/run\/user|fuse/.test(l)).join(' | ')], gdbFor = [];
    for (const pid of all) {
      const cmd = rd('/proc/' + pid + '/cmdline').split('\0'), typ = (cmd.find(a => a.startsWith('--type=')) || '--type=browser').slice(7),
        sub = (cmd.find(a => a.startsWith('--utility-sub-type=')) || '').slice(19);
      out.push('== ' + pid + ' ' + typ + (sub ? ' ' + sub : '') + ' ' + path.basename(cmd[0] || '?'));
      let tasks = []; try { tasks = fs.readdirSync('/proc/' + pid + '/task'); } catch (e) { /* weg */ }
      for (const t of tasks) out.push('  ' + t + ' ' + rd(`/proc/${pid}/task/${t}/comm`).padEnd(16) + ' wchan=' + rd(`/proc/${pid}/task/${t}/wchan`) +
        ' sys=' + rd(`/proc/${pid}/task/${t}/syscall`).split(' ')[0]);
      if (typ === 'browser' || /audio/i.test(sub)) gdbFor.push(pid);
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
