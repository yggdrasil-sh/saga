"""Verzeichnis der Geheimnisse in der Datenbank (Bugs-DB 2928) - Grundlage von python run.py sandbox entschaerfen.

Eine Kopie der Produktivdaten darf nur in eine Sandbox, nachdem alles Geheime weg ist (Entscheidung zu Bugs-DB 2928). Was
geheim ist, steht HIER und nur hier - der Befehl hat keine eigene Liste:

- SPALTEN: jede Spalte mit Geheimnis-Namen (NAME_RX) hat genau einen Eintrag: ZEILE (geheim, die ganze Zeile geht - die
  Tabelle steht in TABELLEN), LEEREN (geheim, nur der Wert wird geleert, die Zeile bleibt) oder "kein Geheimnis: <Grund>".
- TABELLEN: Tabellen, die entschaerfen ganz leert (Zugaenge, Tokens, Abos, Ausgangskoerbe).
- EINSTELLUNGEN (setting.k) und KONTO_KV (user_kv.k, mit * am Ende als Praefix): ALLES (die Zeile geht), Felder im JSON
  (werden geleert) oder "kein Geheimnis: <Grund>". FELDER_KEIN: Felder in auth.DEFAULTS mit Geheimnis-Namen, die keine sind.
- SITZUNGEN: alle Sitzungen enden (users.logout_at = jetzt; Web- und Admin-Sitzungen pruefen diesen Stempel).

Der Waechter-Test (tests/sandbox_db.py) prueft das gegen das echte Schema nach init_schema, gegen auth.SECRET_FIELDS
und auth.DEFAULTS und gegen die setting-/user_kv-Schluessel im Quelltext: eine neue Spalte wie foo.api_secret oder ein
neuer Schluessel ohne Eintrag laesst ihn fehlschlagen. Keine Abhaengigkeit von anderen Saga-Modulen.
"""
import json
import os
import re
import time

ZEILE = "zeile"
LEEREN = "leeren"
ALLES = "alles"

# Geheimnis-Namen: Teilwort (secret, token, passw ...) oder Namensteil zwischen _ (key, hash, pub ...)
NAME_RX = re.compile(r"secret|token|passw|geheim|private|cred|schluessel|kennwort"
                     r"|(?:^|_)(?:key|keys|pw|hash|otp|totp|cert|mac|sig|nonce|code|enc|pub|pubkey|auth|seed|salt|sk|pk|p8|pin|priv)(?:_|$)",
                     re.I)

TABELLEN = {
    # Tokens und Anmeldungen (alle Tokens: API/sga_, OAuth/MCP, App-Anmeldungen, Kopplungen)
    "api_token": "API-Tokens (sga_, auch MCP)",
    "app_token": "App-Schluessel (hk_)",
    "device_login": "Geraete-Anmeldungen der Apps (hkd_)",
    "app_code": "Anmelde-Codes der Apps",
    "pair_code": "QR-Kopplungen der Apps",
    "oauth_client": "OAuth-/MCP-Clients (mit Client-Geheimnis)",
    "oauth_grant": "OAuth-/MCP-Freigaben",
    "oauth_code": "OAuth-Codes",
    "oauth_refresh": "OAuth-Refresh-Tokens",
    "ai_act_token": "Aktions-Tokens aus Mitteilungen",
    "horn_pair": "Kopplungs-Tokens fuer Gjallarhorn-Knoten",
    "raum_pair": "Kopplungen von Raumdisplays",
    "mfa_totp": "TOTP-Geheimnisse (zweiter Faktor per App)",
    "mfa_challenge": "offene Anmelde-Herausforderungen (2FA/Passkey)",
    # Foederation: eigener privater Schluessel (wird beim naechsten Start neu erzeugt), Einladungen
    "fed_self": "Foederations-Schluessel der Instanz (privat)",
    "fed_invite": "Foederations-Einladungen",
    # Push-Abos (Web-Push, ntfy, UnifiedPush, APNs/FCM, Relay, eigene Verbindung)
    "push_sub": "Push-Abos",
    # Zugaenge zu fremden Diensten
    "cal_account": "Kalenderzugaenge (CalDAV)",
    "nc_account": "Nextcloud-Zugaenge",
    "immich_key": "Immich-Schluessel",
    "bookorbit_link": "BookOrbit-Verknuepfungen (Refresh-Token)",
    # Ausgangskoerbe
    "fed_outbox": "Ausgangskorb Foederation",
    "push_queue": "Ausgangskorb Push",
    "push_stream_msg": "Ausgangskorb eigene Push-Verbindung",
    "webhook_delivery": "Ausgangskorb Webhooks",
}

_K = "kein Geheimnis: "
SPALTEN = {
    "ai_act_token.hash": ZEILE,
    "ai_act_token.plan_hash": _K + "Pruefsumme des Plans",
    "ai_act_token.wording_hash": _K + "Pruefsumme des Wortlauts",
    "api_token.hash": ZEILE,
    "app_code.hash": ZEILE,
    "app_token.hash": ZEILE,
    "avatar.g_hash": _K + "Gravatar-Kennung (Hash der Mail-Adresse, oeffentlich abrufbar)",
    "bookorbit_link.secret": ZEILE,
    "cal_account.secret": ZEILE,
    "chat.dm_key": _K + "Zuordnung einer Direktnachricht zu ihren zwei Konten",
    "chat_device.enc_pub": _K + "oeffentlicher Schluessel",
    "chat_device.sign_pub": _K + "oeffentlicher Schluessel",
    "chat_device.sig": _K + "Signatur",
    "chat_device_fed.fed_sig": _K + "Signatur",
    "chat_fed_cert.ident_pub": _K + "oeffentlicher Schluessel",
    "chat_fed_cert.sig": _K + "Signatur",
    "chat_identity.ident_pub": _K + "oeffentlicher Schluessel",
    "chat_identity.backup_pub": _K + "oeffentlicher Schluessel",
    "chat_identity.backup_sig": _K + "Signatur",
    "chat_link.enc_pub": _K + "oeffentlicher Schluessel",
    "chat_link.sign_pub": _K + "oeffentlicher Schluessel",
    "chat_msg.sig": _K + "Signatur",
    "chat_reaction.sig": _K + "Signatur",
    "device_login.hash": ZEILE,
    "fed_dir_local.pub": _K + "oeffentlicher Schluessel",
    "fed_directory.pub": _K + "oeffentlicher Schluessel",
    "fed_invite.code_hash": ZEILE,
    "fed_nonce.nonce": _K + "Wiederholungsschutz eingehender Nachrichten, kein Zugang",
    "fed_peer.public_key": _K + "oeffentlicher Schluessel des Partners",
    "fed_self.private_key": ZEILE,
    "fed_self.public_key": _K + "oeffentlicher Schluessel (die Zeile geht trotzdem: private_key)",
    "horn_ban.pub": _K + "oeffentlicher Schluessel",
    "horn_node.cert": _K + "Zustand des TLS-Zertifikats eines Knotens (state/err), kein Schluessel",
    "horn_node.pub": _K + "oeffentlicher Schluessel",
    "horn_pair.pub": _K + "oeffentlicher Schluessel",
    "horn_pair.token_hash": ZEILE,
    "immich_key.secret": ZEILE,
    "job.plan_hash": _K + "Pruefsumme des Plans",
    "job_change.idem_key": _K + "Idempotenz-Schluessel",
    "job_step.idem_key": _K + "Idempotenz-Schluessel",
    "login_fail.key": _K + "Zaehler-Schluessel fuer Fehlversuche (Konto/Adresse)",
    "mem_archiv.paar_hash": _K + "Pruefsumme eines Inhalts",
    "mem_archiv.text_hash": _K + "Pruefsumme eines Inhalts",
    "mem_archiv_weg.paar_hash": _K + "Pruefsumme eines Inhalts",
    "mem_trace.frage_hash": _K + "Pruefsumme einer Frage",
    "mem_vec.text_hash": _K + "Pruefsumme eines Inhalts",
    "mfa_passkey.cred_id": _K + "Kennung des Passkeys",
    "mfa_passkey.public_key": _K + "oeffentlicher Schluessel",
    "mfa_recovery.hash": _K + "Hash der Wiederherstellungscodes (wie users.password_hash: die Codes selbst stehen nicht "
                              "in der Datenbank; die Konten bleiben in der Kopie nutzbar)",
    "mfa_totp.secret": ZEILE,
    "nc_account.secret": ZEILE,
    "oauth_client.auth_method": _K + "Verfahren der Client-Anmeldung",
    "oauth_client.secret_hash": ZEILE,
    "oauth_code.hash": ZEILE,
    "oauth_refresh.hash": ZEILE,
    "pair_code.hash": ZEILE,
    "pair_code.poll_hash": ZEILE,
    "pair_code.req_app_key": _K + "Merker (Zahl)",
    "push_sub.auth": ZEILE,
    "push_sub.secret": ZEILE,
    "raum_anruf_bestaetigung.cert": _K + "Signatur",
    "raum_anruf_bestaetigung.mac": _K + "MAC ueber oeffentliche Werte (Nachweis, kein Schluessel)",
    "raum_anruf_geraet.cert": _K + "Signatur",
    "raum_anruf_geraet.enc_pub": _K + "oeffentlicher Schluessel",
    "raum_anruf_geraet.ident_pub": _K + "oeffentlicher Schluessel",
    "raum_anruf_geraet.sign_pub": _K + "oeffentlicher Schluessel",
    "raum_device.pubkey": _K + "oeffentlicher Schluessel",
    "raum_device.token_hash": LEEREN,
    "raum_pair.code_hash": ZEILE,
    "raum_pair.geheimnis_hash": ZEILE,
    "raum_pair.ip_key": _K + "Drossel-Schluessel nach Adresse",
    "raum_pair.net_key": _K + "Drossel-Schluessel nach Netz",
    "raum_pair.pubkey": _K + "oeffentlicher Schluessel",
    "user_backup.secret": LEEREN,
    "user_ha.token_am": _K + "Zeitpunkt",
    "user_ha.token_enc": LEEREN,
    "users.password_hash": _K + "Passwort-Hash (das Passwort steht nicht in der Datenbank; Anmelden in der Kopie bleibt "
                                "moeglich - Sitzungen enden trotzdem, siehe SITZUNGEN)",
    "users.pw_changed": _K + "Zeitpunkt",
    "webhook.secret_enc": LEEREN,
    "webhook.token_id": _K + "Verweis auf api_token.id (die Tokens selbst gehen)",
    "webhook_delivery.last_code": _K + "HTTP-Status der letzten Zustellung",
}

# setting.k -> ALLES | (Felder, ...) | "kein Geheimnis: ..." - Abschnitte aus auth.DEFAULTS nur, wenn sie Geheimnisse
# tragen (die uebrigen Felder prueft der Waechter ueber FELDER_KEIN); Schluessel ausserhalb von auth.DEFAULTS alle.
EINSTELLUNGEN = {
    "ai": ("api_key",),
    "ai_embed": ("api_key",),
    "ai_stt": ("api_key",),
    "apns": ("p8",),
    "backup": ("password", "webhook", "s3_key", "s3_secret"),
    "calls": ("turn_secret", "turn_password"),
    "echo": ("passwort",),
    "horn": ("sign_sk",),
    "horn_cf": ("token",),
    "ldap": ("bind_password",),
    "oidc": ("client_secret",),
    "raum": ("api_key",),
    "weather": ("api_key",),
    "push_vapid": ALLES,                 # privater VAPID-Schluessel (Web-Push), wird neu erzeugt
    "push_vapid_old": ALLES,
    "push_relay": ALLES,                 # Schluessel der Relay-Anmeldung, wird neu erzeugt
    "push_relay_old": ALLES,
    "push_relay_state": _K + "Zustand der Relay-Verbindung",
    "backup_state": _K + "Zustand der Backups",
    "chat_contact_fill": _K + "Merker (einmaliger Abgleich)",
    "contact_fill": _K + "Merker (einmaliger Abgleich)",
    "chat_v3_since": _K + "Zeitpunkt",
    "fed_dir_floor": _K + "Zaehler",
    "fed_epoch_mark": _K + "Zaehler",
    "horn_rekey": _K + "Zeitpunkt",
    "horn_remote": _K + "Adressen geteilter Knoten",
    "pageindex": _K + "Versionsmerker",
    "raum_ki_aus": _K + "Zaehler",
}
FELDER_KEIN = {
    "allow_private_hosts": _K + "Schalter",
    "api.max_tokens": _K + "Hoechstzahl",
    "apns.key_id": _K + "Kennung des Apple-Schluessels (der Schluessel selbst: p8)",
    "backup.secrets": _K + "Schalter (Geheimnisse mitsichern)",
    "horn.sign_pk": _K + "oeffentlicher Schluessel",
    "ldap.password_login": _K + "Schalter",
    "raum.quota_month_tokens": _K + "Kontingent",
}

# user_kv.k (mit * am Ende: Praefix) -> ALLES | (Felder, ...) | "kein Geheimnis: ..."
KONTO_KV = {
    "oidc.idt.*": ALLES,                 # ID-Token des Anmeldeanbieters (fuer die Abmeldung)
    "raum.ki_schluessel": ALLES,         # eigener KI-Schluessel des Kontos (Raumdisplay)
    "raum.stimme": ("key",),             # Stimm-Schluessel des Kontos (Raumdisplay)
    "raum.stimme_zaehler": _K + "Zaehler",
    "raum.stimme_status": _K + "Zustand",
    "raum.ki_hinweise": _K + "Merker",
    "raum.ablage:*": _K + "Seitenverweis",
    "raum.ablage.*": _K + "Seitenverweis",
    "chat_trust": _K + "vom Browser verschluesselter Vertrauens-Stand (ohne Schluessel des Kontos unlesbar)",
    "mfa_uh": _K + "Passkey-Benutzerkennung (zufaellig, nicht geheim)",
    "mfa_reset": _K + "Protokoll",
    "app_widgets": _K + "Widget-Seiten je Geraet",
    "memory.*": _K + "Einstellungen und Zaehler des Gedaechtnisses",
    "ai_asks": _K + "Zeitpunkte der Fragen (Grenzen je 24 h)",
    "ai_history": _K + "Schalter",
    "ai_prefs": _K + "Einstellungen",
    "ai_quiet": _K + "Einstellungen",
    "ai_sources": _K + "Einstellungen",
    "ai_today": _K + "Einstellungen",
    "bookorbit_notes_home": _K + "Seitenverweis",
    "bookorbit_page:*": _K + "Seitenverweis",
    "contacts.cc": _K + "Landesvorwahl",
    "editor_tiptap": _K + "Schalter",
    "fed_directory": _K + "Schalter",
    "first_steps": _K + "Merker",
    "inbox": _K + "Seitenverweis",
    "lang": _K + "Sprache",
    "lang_seen": _K + "Sprache",
    "notify_off": _K + "Einstellungen",
    "push": _K + "Einstellungen fuer Mitteilungen",
    "start_page": _K + "Seitenverweis",
    "status_held": _K + "Zaehler",
    "task_due": _K + "Einstellungen",
    "task_due_sent": _K + "Merker",
    "today_view": _K + "Einstellung",
    "chat_receipts": _K + "Schalter",
    "chat_online": _K + "Schalter",
    "raum.aufgeraeumt:*": _K + "Merker (Datum)",
}

SITZUNGEN = ("users", "logout_at")


def geheim(eintrag):
    return eintrag in (ZEILE, LEEREN, ALLES) or isinstance(eintrag, tuple)


# --- entschaerfen ---------------------------------------------------------------------------------------------------
class Abbruch(RuntimeError):
    """Testhaken: Abbruch mitten in entschaerfen (SAGA_TEST_HOOKS=1, SAGA_TEST_ENTSCHAERFEN_ABBRUCH=<schritt>)."""


def _kv_where(muster):
    if muster.endswith("*"):
        return "strpos(k, ?) = 1", muster[:-1]
    return "k = ?", muster


def _leer_wert(c, t, s):
    """Leer-Wert einer Spalte: NULL (wenn erlaubt), sonst '' - bei eindeutigem Index ein zufaelliger, nie gueltiger Wert."""
    r = c.execute("SELECT is_nullable FROM information_schema.columns WHERE table_schema='public' AND table_name=? "
                  "AND column_name=?", (t, s)).fetchone()
    if r is None:
        raise RuntimeError(f"Spalte {t}.{s} fehlt im Schema")
    if r[0] == "YES":
        return "NULL", "IS NOT NULL"
    uniq = c.execute("SELECT 1 FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum = ANY(i.indkey) "
                     "WHERE i.indrelid = ?::regclass AND i.indisunique AND a.attname=? AND i.indnatts=1", (t, s)).fetchone()
    if uniq:
        return "'entschaerft-' || md5(random()::text || clock_timestamp()::text)", "NOT LIKE 'entschaerft-%'"
    return "''", "<> ''"


def _json(v):
    try:
        d = json.loads(v)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def schritte(c):
    """Was entschaerfen tut, in dieser Reihenfolge -> [(art, ziel, beschreibung, anzahl)] - nur Anzahlen, keine Inhalte.
    Fehlt eine Tabelle oder Spalte des Verzeichnisses: RuntimeError (Schema passt nicht, nichts tun)."""
    out = []
    for t, why in TABELLEN.items():
        if c.execute("SELECT to_regclass(?)", ("public." + t,)).fetchone()[0] is None:
            raise RuntimeError(f"Tabelle {t} fehlt im Schema")
        out.append(("tabelle", t, why, int(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])))
    for key, art in SPALTEN.items():
        if art != LEEREN:
            continue
        t, s = key.split(".")
        _, cond = _leer_wert(c, t, s)
        out.append(("spalte", key, "Wert geleert", int(c.execute(f"SELECT COUNT(*) FROM {t} WHERE {s} {cond}").fetchone()[0])))
    for k, art in EINSTELLUNGEN.items():
        if not geheim(art):
            continue
        r = c.execute("SELECT v FROM setting WHERE k=?", (k,)).fetchone()
        if art == ALLES:
            out.append(("einstellung", k, "Einstellung geloescht", 1 if r else 0))
        else:
            d = _json(r[0]) if r else None
            n = sum(1 for f in art if d and d.get(f))
            out.append(("einstellung", k + "." + "/".join(art), "Felder geleert", n))
    for k, art in KONTO_KV.items():
        if not geheim(art):
            continue
        w, p = _kv_where(k)
        if art == ALLES:
            out.append(("konto_kv", k, "Eintraege geloescht", int(c.execute(f"SELECT COUNT(*) FROM user_kv WHERE {w}", (p,)).fetchone()[0])))
        else:
            n = 0
            for (v,) in c.execute(f"SELECT v FROM user_kv WHERE {w}", (p,)).fetchall():
                d = _json(v)
                n += sum(1 for f in art if d and d.get(f))
            out.append(("konto_kv", k + "." + "/".join(art), "Felder geleert", n))
    t, s = SITZUNGEN
    out.append(("sitzungen", f"{t}.{s}", "alle Sitzungen beenden (Konten)", int(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])))
    return out


def _abbruch_nach():
    if os.environ.get("SAGA_TEST_HOOKS") != "1":
        return None
    v = os.environ.get("SAGA_TEST_ENTSCHAERFEN_ABBRUCH", "")
    return int(v) if v.isdigit() else None


def ausfuehren(c):
    """Alles Geheime loeschen - in der Transaktion des Aufrufers (with db.connect() as c, c:). Scheitert ein Schritt,
    rollt der Aufrufer alles zurueck. -> [(art, ziel, beschreibung, anzahl)] wie schritte()."""
    stop = _abbruch_nach()
    done = []

    def tick():
        if stop is not None and len(done) >= stop:
            raise Abbruch(f"Testhaken: Abbruch nach Schritt {len(done)}")
    for t, why in TABELLEN.items():
        tick()
        done.append(("tabelle", t, why, c.execute(f"DELETE FROM {t}").rowcount))
    for key, art in SPALTEN.items():
        if art != LEEREN:
            continue
        tick()
        t, s = key.split(".")
        val, cond = _leer_wert(c, t, s)
        done.append(("spalte", key, "Wert geleert", c.execute(f"UPDATE {t} SET {s} = {val} WHERE {s} {cond}").rowcount))
    for k, art in EINSTELLUNGEN.items():
        if not geheim(art):
            continue
        tick()
        if art == ALLES:
            done.append(("einstellung", k, "Einstellung geloescht", c.execute("DELETE FROM setting WHERE k=?", (k,)).rowcount))
            continue
        r = c.execute("SELECT v FROM setting WHERE k=? FOR UPDATE", (k,)).fetchone()
        d = _json(r[0]) if r else None
        n = 0
        if d:
            for f in art:
                if d.get(f):
                    d[f] = ""
                    n += 1
            if n:
                c.execute("UPDATE setting SET v=? WHERE k=?", (json.dumps(d, ensure_ascii=False), k))
        done.append(("einstellung", k + "." + "/".join(art), "Felder geleert", n))
    for k, art in KONTO_KV.items():
        if not geheim(art):
            continue
        tick()
        w, p = _kv_where(k)
        if art == ALLES:
            done.append(("konto_kv", k, "Eintraege geloescht", c.execute(f"DELETE FROM user_kv WHERE {w}", (p,)).rowcount))
            continue
        n = 0
        for uid, kk, v in c.execute(f"SELECT uid, k, v FROM user_kv WHERE {w} FOR UPDATE", (p,)).fetchall():
            d = _json(v)
            hit = [f for f in art if d and d.get(f)]
            if hit:
                for f in hit:
                    d.pop(f, None)
                c.execute("UPDATE user_kv SET v=? WHERE uid=? AND k=?", (json.dumps(d, sort_keys=True), uid, kk))
                n += len(hit)
        done.append(("konto_kv", k + "." + "/".join(art), "Felder geleert", n))
    tick()
    t, s = SITZUNGEN
    done.append(("sitzungen", f"{t}.{s}", "alle Sitzungen beenden (Konten)", c.execute(f"UPDATE {t} SET {s}=?", (time.time(),)).rowcount))
    tick()
    return done
