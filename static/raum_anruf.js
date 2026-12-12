/* Raumdisplay fuer Anrufe bestaetigen (3490 Stufe 1, Paket 2; templates/raum_anruf.html, saga/raum_anruf.py).
   Das Geheimnis s steht nur im URL-Fragment (#s=...): es wird hier gelesen, danach aus der Adresszeile entfernt und geht in
   keine Anfrage - nur der MAC (HMAC mit s) verlaesst den Browser. Kryptografie ueber libsodium.js und static/chat-crypto.js (lp);
   die Chat-Schluessel liegen wie in static/chat.js in IndexedDB "saga-chat" (Eintrag keys:<Konto>, je Konto getrennt).
   Kodierung: cert = Ed25519(ident_sk) ueber lp("saga-raum/v1/anruf-geraet", uid, id, enc_pub, sign_pub);
   tag = HMAC-SHA256(s, lp("disp", uid, id, sign_pub, enc_pub)); mac = HMAC-SHA256(s, lp("owner", ident_pub, cert)). */
(function () {
  'use strict';
  var STASH = 'saga-raum-anruf-s:';                       // nur sessionStorage dieses Tabs, nur ueber die Anmeldung hinweg
  var dict = window.SAGA_I18N || {};
  function T(k, p) {
    var s = Object.prototype.hasOwnProperty.call(dict, k) ? dict[k] : k;
    if (p) s = s.replace(/\{(\w+)\}/g, function (m, n) { return Object.prototype.hasOwnProperty.call(p, n) ? String(p[n]) : m; });
    return s;
  }
  function $(id) { return document.getElementById(id); }
  function fragmentS() {                                  // "#s=<Wert>" -> Wert | ''
    var m = /(?:^#|&)s=([A-Za-z0-9_-]{16,64})(?:&|$)/.exec(location.hash || '');
    return m ? m[1] : '';
  }
  function dropHash() {                                   // Adresszeile und Verlauf ohne s
    try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* egal */ }
  }
  function bidOf() { return new URLSearchParams(location.search).get('d') || ''; }

  // --- Nicht angemeldet: s nur in diesem Tab merken, dann zur Anmeldung ---------------------------------------------------------
  var lg = $('ra-login');
  if (lg) {
    var s0 = fragmentS(), b0 = bidOf();
    if (s0 && /^[0-9a-f]{32}$/.test(b0)) { try { sessionStorage.setItem(STASH + b0, s0); } catch (e) { /* ohne Merken: Scan wiederholen */ } }
    dropHash();
    location.replace(lg.dataset.login);
    return;
  }

  var root = $('ra-root');
  if (!root) return;
  var bid = root.dataset.bid, uid = root.dataset.uid, busy = false;
  var S = fragmentS();
  if (!S) { try { S = sessionStorage.getItem(STASH + bid) || ''; } catch (e) { S = ''; } }
  try { sessionStorage.removeItem(STASH + bid); } catch (e) { /* egal */ }
  dropHash();

  function show(id, txt) { var e = $(id); if (txt != null) e.textContent = txt; e.hidden = false; }
  function hide(id) { $(id).hidden = true; }
  function fail(msg, hint, chats) {                       // Fehler: Hinweis, Knopf weg
    hide('ra-load'); hide('ra-info'); show('ra-err', msg);
    if (hint) show('ra-hint', hint);
    if (chats) $('ra-chats').hidden = false;
  }
  function eq(a, b) { return !!a && !!b && a.length === b.length && window.sodium.memcmp(a, b); }
  function hmac(key, msg) {
    var st = window.sodium.crypto_auth_hmacsha256_init(key);
    window.sodium.crypto_auth_hmacsha256_update(st, msg);
    return window.sodium.crypto_auth_hmacsha256_final(st);
  }
  function sBytes(v) {                                    // 22 Zeichen base64url (16 Byte) oder 32 Hex
    var S1 = window.sodium, b = /^[0-9a-f]{32}$/.test(v) ? S1.from_hex(v) : S1.from_base64(v, S1.base64_variants.URLSAFE_NO_PADDING);
    if (b.length !== 16) throw new Error('s');
    return b;
  }
  function fetchKeys() {                                  // IndexedDB wie static/chat.js; fehlt sie, gibt es keine Einrichtung
    return new Promise(function (res) {
      var r;
      try { r = indexedDB.open('saga-chat', 1); } catch (e) { res(null); return; }
      r.onupgradeneeded = function () { r.result.createObjectStore('kv'); };
      r.onerror = function () { res(null); };
      r.onsuccess = function () {
        var db = r.result, g;
        try { g = db.transaction('kv', 'readonly').objectStore('kv').get('keys:' + uid); } catch (e) { db.close(); res(null); return; }
        g.onsuccess = function () { db.close(); res(g.result || null); };
        g.onerror = function () { db.close(); res(null); };
      };
    });
  }
  function errText(st, d) {                               // Server-Fehlercodes -> Satz fuer Menschen
    var c = d && d.code;
    if (c === 'raum_bestaetigung_abgelaufen' || st === 410) return T('Die Bestätigung ist abgelaufen. Am Display eine neue starten.');
    if (c === 'raum_bestaetigung_benutzt') return T('Dieses Display ist schon bestätigt.');
    if (c === 'raum_bestaetigung_unbekannt' || st === 404) return T('Diese Bestätigung gibt es nicht (mehr) oder sie gehört zu einem anderen Konto. Am Display neu starten.');
    if (c === 'raum_identitaet') return T('Der Identitätsschlüssel passt nicht zu deinem Konto. Chats öffnen und neu versuchen.');
    if (c === 'raum_keine_identitaet') return T('Chats sind für dieses Konto noch nicht eingerichtet.');
    if (c === 'mfa_setup_required') return T('Richte zuerst deinen zweiten Faktor ein (Sicherheit), dann bestätige das Display erneut.');
    if (st === 429 || c === 'raum_zu_viele') return T('Zu viele Versuche – bitte später erneut versuchen.');
    if (st === 401) return T('Du bist nicht mehr angemeldet. Seite neu laden und anmelden.');
    return (d && d.error) || T('Bestätigen hat nicht geklappt – bitte noch einmal versuchen.');
  }
  function api(method, url, body) {
    return fetch(url, { method: method, credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Saga': '1' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return { st: r.status, ok: r.ok, d: d || {} }; }); });
  }

  if (!S) { fail(T('Der Link ist unvollständig: Der Code fehlt. Scanne den QR-Code am Display noch einmal.')); return; }
  if (!window.sodium || !window.SagaChatCrypto) { fail(T('Die Verschlüsselungs-Bibliothek konnte nicht geladen werden.')); return; }

  window.sodium.ready.then(function () {
    var X = window.SagaChatCrypto(window.sodium), sodium = window.sodium, s;
    try { s = sBytes(S); } catch (e) { fail(T('Der Link ist unvollständig: Der Code fehlt. Scanne den QR-Code am Display noch einmal.')); return; }
    S = null;
    return api('GET', '/api/settings/raum/anruf/bestaetigung/' + encodeURIComponent(bid)).then(function (r) {
      if (!r.ok) { fail(errText(r.st, r.d), r.d.code === 'raum_keine_identitaet' ? T('Bitte auf einem Gerät bestätigen, auf dem deine Chats eingerichtet sind.') : '',
                        r.d.code === 'raum_keine_identitaet'); return; }
      var d = r.d, sp, ep, tag, ip;
      try { sp = X.unb64(d.sign_pub, 32); ep = X.unb64(d.enc_pub, 32); tag = X.unb64(d.tag, 32); ip = X.unb64(d.ident_pub, 32); }
      catch (e) { fail(T('Ungültige Antwort des Servers.')); return; }
      if (d.uid !== uid) { fail(T('Diese Bestätigung gehört zu einem anderen Konto.')); return; }
      // 1. Passt der Code zu diesem Display? (Tag mit s) - sonst nichts signieren
      if (!eq(hmac(s, X.lp('disp', uid, d.id, sp, ep)), tag)) {
        fail(T('Dieser Code passt nicht zu diesem Display. Es wurde nichts bestätigt – scanne den QR-Code am Display noch einmal.'));
        return;
      }
      // 2. Chat-Identitaet dieses Browsers fuer genau dieses Konto
      return fetchKeys().then(function (K) {
        if (!K || !K.ident_sk) {
          fail(T('In diesem Browser sind deine Chats nicht eingerichtet.'), T('Bitte auf einem Gerät bestätigen, auf dem deine Chats eingerichtet sind.'), true);
          return;
        }
        if (!eq(K.ident_pk, ip) || !eq(sodium.crypto_sign_ed25519_sk_to_pk(K.ident_sk), ip)) {
          fail(T('Die Chat-Schlüssel in diesem Browser passen nicht zu deinem Konto.'), T('Bitte auf einem Gerät bestätigen, auf dem deine Chats eingerichtet sind.'), true);
          return;
        }
        var sum = sodium.to_hex(sodium.crypto_generichash(8, X.lp('saga-raum/v1/anruf-pruefsumme', sp, ep))).replace(/(.{4})(?=.)/g, '$1 ');
        $('ra-name').textContent = d.display.name || d.display.raum || '';
        $('ra-raum').textContent = d.display.raum || '–';
        $('ra-sum').textContent = sum;
        hide('ra-load'); show('ra-info');
        var go = $('ra-go');
        go.addEventListener('click', function () {
          if (busy) return;
          busy = true; go.disabled = true; hide('ra-err'); hide('ra-hint');
          var cert, mac;
          try {
            cert = sodium.crypto_sign_detached(X.lp('saga-raum/v1/anruf-geraet', uid, d.id, ep, sp), K.ident_sk);
            mac = hmac(s, X.lp('owner', ip, cert));
          } catch (e) { busy = false; go.disabled = false; show('ra-err', T('Bestätigen hat nicht geklappt – bitte noch einmal versuchen.')); return; }
          api('POST', '/api/settings/raum/anruf/bestaetigung/' + encodeURIComponent(bid),
              { cert: X.b64(cert), ident_pub: X.b64(ip), mac: X.b64(mac) }).then(function (r2) {
            if (r2.ok && r2.d.ok) {
              hide('ra-info'); show('ra-done', T('Bestätigt – das Display übernimmt es in wenigen Sekunden.'));
              return;
            }
            busy = false;
            var final = r2.st === 410 || r2.st === 404 || r2.d.code === 'raum_bestaetigung_benutzt';
            go.disabled = final;
            show('ra-err', errText(r2.st, r2.d));
            if (r2.d.code === 'raum_identitaet') $('ra-chats').hidden = false;
          }, function () { busy = false; go.disabled = false; show('ra-err', T('Bestätigen hat nicht geklappt – bitte noch einmal versuchen.')); });
        });
      });
    });
  }).catch(function () { fail(T('Bestätigen hat nicht geklappt – bitte noch einmal versuchen.')); });
})();
