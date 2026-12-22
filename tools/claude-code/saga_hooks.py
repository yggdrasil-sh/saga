#!/usr/bin/env python3
"""Saga-Gedaechtnis fuer Claude Code (2.6, Bugs-DB 2581, Anleitung docs/CLAUDE-CODE-HOOKS.md, Vertrag docs/MEMORY.md).

Ein Skript fuer zwei Hooks (nur Standardbibliothek, Python >= 3.9):
- SessionStart (startup, resume, clear, compact): GET /api/v1/memory/core -> Ich-Kern als additionalContext.
- UserPromptSubmit: Eingabe aus stdin ("prompt") ohne Claude-Code-Huellen (Agenten-/Werkzeug-Meldungen wie
  <task-notification>, <agent-message>, <system-reminder>; 2715), uebersprungen bei < 12 Zeichen oder /befehl.
  POST /api/v1/memory/recall mit dem Projekt aus SAGA_PROJEKT bzw. der Ordner-Zuordnung -> Treffer als
  additionalContext; ohne Treffer nichts. Ab Version 3 (2918) mit "einblendung": true - der Server zaehlt das nicht als
  ausdruecklichen Abruf (Dauerbrenner-Abzug); aeltere Server ignorieren das Feld und zaehlen wie bisher.
  Ab Version 4 (3986) wird die Eingabe vorher mit demselben Geheimnisfilter wie das Archiv geschwaerzt (Block GEHEIM).
Ausgabe: {"hookSpecificOutput": {"hookEventName": ..., "additionalContext": "<saga-data-Rahmen vom Server>"}}.

Nie blockieren: Gesamtzeit hoechstens 1,5 s (Einstellung "timeout"), jeder Fehler -> still exit 0 (eine Zeile ohne Inhalte
in ~/.cache/saga-hooks.log). Zugang: Adresse aus der Einstellung, sga_-Token mit Bereich "memory" aus dem macOS-
Schluesselbund (security find-generic-password) oder aus einer Datei mit chmod 600 - nie aus settings.json, nie ausgegeben.

Einstellung ~/.config/saga/hooks.json (anderer Ort: SAGA_HOOKS_CONFIG):
  {"url": "https://saga.example.org",
   "keychain": {"service": "saga-hooks", "account": "default"},   (oder "token_file": "~/.config/saga/token")
   "projects": {"~/src/saga": "Saga", "~/src/homelab": "Homelab"},
   "limit": 5, "timeout": 1.5, "min_chars": 12}
Umgebung: SAGA_PROJEKT (geht vor der Zuordnung), SAGA_URL (geht vor "url"), SAGA_TOKEN_FILE (geht vor Schluesselbund/Datei).
Aufruf von Hand zum Pruefen: echo '{"hook_event_name":"UserPromptSubmit","prompt":"Wie war das mit ...?"}' | python3 saga_hooks.py"""
import json
import os
import re
import ssl
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

VERSION = "4"
LOG = os.path.expanduser("~/.cache/saga-hooks.log")
LOG_MAX = 256 * 1024
CONFIG = os.path.expanduser(os.environ.get("SAGA_HOOKS_CONFIG") or "~/.config/saga/hooks.json")
EVENTS = ("SessionStart", "UserPromptSubmit")
TEXT_MAX = 4000
_T0 = time.monotonic()
# 2715: Huellen, die Claude Code als "prompt" uebergibt (Meldungen von Agenten und Werkzeugen, Systemhinweise) - keine
# Eingabe der Person. Block ab Zeilenanfang bis zum passenden Ende-Tag (fehlt es: nur die Zeile). Gleiche Liste wie
# saga/memory.py (ENVELOPE_TAGS), der Server bereinigt zusaetzlich.
ENVELOPE_TAGS = ("task-notification", "agent-message", "cross-session-message", "teammate-message", "system-reminder",
                 "local-command-stdout", "local-command-stderr", "local-command-caveat", "command-name", "command-message",
                 "command-args", "bash-input", "bash-stdout", "bash-stderr", "user-prompt-submit-hook")
_ENV_BLOCK = re.compile(r"^[ \t]*<(%s)(?:\s[^<>]*)?>(?:.*?</\1\s*>|[^\n]*)" % "|".join(ENVELOPE_TAGS), re.M | re.S)
_ENV_LINE = re.compile(r"^[ \t]*(?:Another Claude session sent a message:|Full transcript available at:)[^\n]*$", re.M)
_ENV_NOTE = re.compile(r"^[ \t]*\[SYSTEM NOTIFICATION - NOT USER INPUT\].*?(?:\n[ \t]*\n|\Z)", re.M | re.S)
SCAN_MAX = 16 * TEXT_MAX
_DONE = threading.Event()                # Ausgabe beginnt: der Waechter beendet nicht mehr mitten im JSON


# 3986: Geheimnisfilter wie das Archiv - die Eingabe geht erst geschwaerzt an den Server (Passwoerter, Tokens, Schluessel
# im Prompt landen sonst in Spuren, Embedding-Anfragen und Zwischenspeichern).
# --- GEHEIM-ANFANG (gleich in saga/memory_geheim.py und tools/claude-code/saga_archiv.py; 3986) ---
import base64 as _b64
import math as _math
import re as _re
from bisect import bisect_right as _bisect
from urllib.parse import quote as _quote, quote_plus as _quote_plus

GEHEIM_VERSION = 5
BEKANNT_MIN = 8                     # bekannte Werte erst ab so vielen Zeichen (kuerzere treffen zu viel Fliesstext)
_I = _re.I


def _marke(art):
    return "[GEHEIM:" + art + "]"


# Ganze Bloecke (private Schluessel): bis zum passenden Ende oder - fehlt es (abgeschnittene Ausgabe) - bis zum Textende
BLOECKE = (
    ("schluessel", _re.compile(r"-----BEGIN ([A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?)-----.*?(?:-----END \1-----|\Z)", _re.S)),
    ("schluessel", _re.compile(r"PuTTY-User-Key-File-\d+:.*?(?:Private-MAC:[^\n]*|\Z)", _re.S)),
    ("schluessel", _re.compile(r"\bAGE-SECRET-KEY-1[0-9A-Z]{40,}")),
)
# Tokens mit festem Praefix (Reihenfolge: spezielle vor allgemeinen, z. B. sk-ant vor sk-)
TOKENS = (
    ("github", _re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,255}|github_pat_[A-Za-z0-9_]{40,255})")),
    ("anthropic", _re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai", _re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}")),
    ("slack", _re.compile(r"\bxox[abprse]-[A-Za-z0-9-]{10,}|\bxapp-\d-[A-Za-z0-9-]{10,}"
                          r"|https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+")),
    ("aws", _re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}\b")),
    ("google", _re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("gitlab", _re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("huggingface", _re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("npm", _re.compile(r"\bnpm_[A-Za-z0-9]{36,}")),
    ("stripe", _re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("sendgrid", _re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}")),
    ("telegram", _re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{33}")),
    ("jwt", _re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("saga", _re.compile(r"\b(?:sga|sgo|hkd|hk|sgr)_[A-Za-z0-9_-]{32,}")),
    ("hash", _re.compile(r"\$(?:apr1|2[abxy]|1|5|6|y|argon2(?:id|i|d))\$[^\s:\"']{8,}")),     # htpasswd/shadow/bcrypt/argon2
)
# Wert eines Befehlsarguments: in Anfuehrungszeichen ganz (Passphrasen mit Leerzeichen; fehlt das schliessende Zeichen, bis
# zum Zeilenende), sonst bis zum naechsten Leerraum. _ARG: nach Leerzeichen (beginnt nicht mit - , das waere die naechste
# Option); _ARG_EQ: nach = oder direkt angehaengt (-pX)
_ARG_Q = r"\"[^\"\n]{1,400}(?:\"|(?=\n)|\Z)|'[^'\n]{1,400}(?:'|(?=\n)|\Z)"
_ARG = r"(?:" + _ARG_Q + r"|[^\s\"'-]\S*)"
_ARG_EQ = r"(?:" + _ARG_Q + r"|[^\s\"']\S*)"
# Benutzer:Passwort (-u bob:X, -u "bob:X Y", -U bob%X): steht ein Anführungszeichen vor dem Benutzer, reicht der Wert bis zu
# dessen Gegenstueck (bedingte Gruppe uq)
def _benutzer(option, trenner):
    return (option + r"(?![\"']?\d{1,10}" + trenner + r"\d{1,10}[\"']?(?:\s|$))"     # docker -u 1000:1000 (uid:gid)
            r"(?P<uq>[\"'])?[^\s" + trenner + r"\"'@]{1,200}" + trenner +
            r"(?P<v>(?(uq)[^\"'\n]{1,400}|" + _ARG_EQ + r"))")


# Befehle, die ein Passwort von der Standardeingabe lesen (fuer echo ... | X und X ... <<< wert)
_STDIN_BEFEHL = (r"(?:--password-stdin|--passwd-on-stdin|--passphrase-fd|\bsudo(?:[ \t]+-[a-zA-Z]+)*?[ \t]+-[a-zA-Z]*S\b|"
                 r"\bsudo\b[^\n|;]{0,60}?--stdin\b|\b(?:vncpasswd|smbpasswd|passwd|mkpasswd|htpasswd|htdigest|kinit|cryptsetup|"
                 r"smbclient|wg[ \t]+pubkey|openssl[ \t]+passwd|pass[ \t]+insert|zfs[ \t]+load-key|pveum[ \t]+passwd)\b)")
_STDIN_WORT = r"(?:" + _ARG_Q + r"|(?!(?:echo|printf)\b)(?:[^\s\"'|;&]|&(?!&))+)"
_STDIN_ARGS = _STDIN_WORT + r"(?:[ \t]+" + _STDIN_WORT + r"){0,8}"
# Optionen mit Passwort-Namen (--password, --db-password=, -pw, --client-secret, --api-key, --setup-key ...): der Name
# endet auf das Stichwort; nicht bei Schaltern wie --ask-pass, --no-password, --password-stdin (endet nicht auf das Wort)
_OPT_KW = (r"(?:passphrase|passwords?|passwd|pass|pwd?|secret|token|api-?key|apikey|auth-?key|setup-?key|psk|"
           r"access-?key|private-?key|pin|puk)")
_OPT_NICHT = r"(?!(?:no|skip|ask|prompt|show|reset|change|generate|gen|random|require|force|forgot|empty|with|without|use|" \
             r"disable|enable|print|read|stdin|list|rotate|revoke|delete|create)-)"
# Kopfzeilen und Befehlszeilen: Gruppe 1 (oder alles vor der Gruppe v) bleibt stehen, Gruppe 2 bzw. v wird ersetzt; ein
# dritter Eintrag ist ein Befehlswort, das in derselben Zeile davor stehen muss (_vor_wort, Laufzeit linear)
KOEPFE = (
    ("header", _re.compile(r"((?:proxy-)?authorization\s*[:=]\s*[\"']?(?:(?:bearer|basic|token|bot|digest|apikey)\s+)?)"
                           r"([^\s\"',;]+)", _I)),
    ("header", _re.compile(r"(\bbearer\s+)([A-Za-z0-9._~+/=-]{12,})", _I)),
    ("header", _re.compile(r"((?:set-)?cookie\s*:\s*)([^\n\"']+)", _I)),   # 3986: wie main (Erweiterungen -> Folgeticket)
    ("header", _re.compile(r"(x-(?:api|auth|access)-(?:key|token)\s*[:=]\s*[\"']?)([^\s\"']+)", _I)),
    ("wert", _re.compile(_benutzer(r"(?:\s-u[ \t]*|--user(?:=|[ \t]+))", ":"))),
    ("url", _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>\[]{0,200}:)([^\s@/\"'<>]{1,400})(?=@)", _I)),
    ("url", _re.compile(r"([?&](?:access_token|refresh_token|id_token|token|api_key|apikey|key|secret|client_secret|password|"
                        r"passwd|pwd|sig|signature|auth)=)([^&\s\"'#]+)", _I)),
    # allgemeine Regel fuer Optionen (Name aus der Passwort-Familie, Wert nach = oder Leerzeichen)
    ("wert", _re.compile(r"(?<![\w-])-{1,2}" + _OPT_NICHT + r"(?:[a-z0-9]{1,30}[-_.]){0,4}" + _OPT_KW +
                         r"(?:=|[ \t]+(?!-))(?P<v>" + _ARG_EQ + r")", _I)),
    ("wert", _re.compile(r"(\bsshpass\s+-p[ \t]*)(" + _ARG + r")")),
    # angehaengt: mysql -pX, 7z -pX (mysql -p X fragt nach dem Passwort, X ist die Datenbank)
    ("wert", _re.compile(r"(\s-p)(" + _ARG_EQ + r")"), _re.compile(r"\b(?:mysql(?:dump|admin|import|show|check)?|mariadb[\w-]{0,10}|7z[ar]?)\b")),
    ("wert", _re.compile(r"(\s-p[ \t]*)(" + _ARG + r")"),
     _re.compile(r"\b(?:(?:docker|podman|helm|buildah|skopeo)\s{1,10}(?:registry\s{1,10})?login|mongo(?:sh|dump|restore|import|export)?|"
                 r"usermod|useradd)\b")),
    ("wert", _re.compile(r"(\s-P[ \t]*)(" + _ARG + r")"), _re.compile(r"\b(?:(?:un)?zip|mosquitto_(?:pub|sub|rr))\b")),
    ("wert", _re.compile(r"(\s-a[ \t]*)(" + _ARG + r")"), _re.compile(r"\bredis-cli\b")),
    # echo/printf X | <liest ein Passwort von der Standardeingabe> (sudo -S, docker login --password-stdin, chpasswd, passwd,
    # kinit, cryptsetup ...): alle Argumente bis zum | (ein Argument ohne Anfuehrungszeichen ist ein Wort; echo/printf und &&
    # beenden die Folge, sonst reichte ein frueheres echo nach dem Schwaerzen bis zum | - zweiter Lauf)
    ("wert", _re.compile(r"(\b(?:echo|printf)[ \t]+(?:-[a-zA-Z]{1,3}[ \t]+){0,2})(" + _STDIN_ARGS +
                         r")(?=[ \t]*\|[^\n]{0,300}?(?:" + _STDIN_BEFEHL + r"|\bchpasswd\b))")),
    ("wert", _re.compile(r"(\bchpasswd\b[^\n]{0,100}?<<<[ \t]*[\"']?[^\s:\"']{1,64}:)([^\"'\n]{1,400})")),
    # <Befehl> ... <<< wert (sudo -S true <<< 'pw', cryptsetup ... <<< pw, pass insert x <<< pw); chpasswd oben (Benutzer bleibt)
    ("wert", _re.compile(r"(" + _STDIN_BEFEHL + r"[^\n<|;]{0,200}?<<<[ \t]*)(" + _ARG + r")")),
    ("wert", _re.compile(r"(\s-w[ \t]*)(" + _ARG + r")"), _re.compile(r"\bldap\w{0,20}\b")),
    ("wert", _re.compile(_benutzer(r"(?:\s-U[ \t]*|--user(?:=|[ \t]+))", "%"))),
    ("wert", _re.compile(r"(\bhtpasswd(?=[^\n]{0,300}?\s-[a-zA-Z]{0,8}b)(?:\s+-[a-zA-Z]+){0,6}\s+\S+\s+\S+\s+)(" + _ARG + r")")),
    ("wert", _re.compile(r"(\s(?:password|psk|wifi-sec\.psk|802-1x\.password)[ \t]+)(" + _ARG + r")", _I),
     _re.compile(r"\bnmcli\b", _I)),
    ("wert", _re.compile(r"(\bwpa_passphrase[ \t]+(?:\"[^\"\n]{1,100}\"|'[^'\n]{1,100}'|\S+)[ \t]+)(" + _ARG + r")")),
    ("wert", _re.compile(r"(\brclone[ \t]+obscure[ \t]+)(" + _ARG + r")")),
    # openssl -pass pass:X, -passin "pass:X Y", -passout 'pass:X' (env:, file:, fd: sind keine Geheimnisse)
    ("wert", _re.compile(r"(\s-pass(?:in|out)?[ \t]+(?P<oq>[\"'])?pass:)(?P<v>(?(oq)[^\"'\n]{1,400}|\S+))")),
    ("wert", _re.compile(r"(\b(?:password|identified\s+by)\s+')([^'\n]{1,400})(?=')", _I)),
    ("wert", _re.compile(r"(\blogin\s+\S+\s+password\s+)(\S+)")),
    ("wert", _re.compile(r"(^[ \t]*password[ \t]+)(\S+)[ \t]*$", _re.M)),
    ("wert", _re.compile(r"(^[^\s:]+:(?:\d{1,5}|\*):[^\s:]+:[^\s:]+:)(\S+)$", _re.M)),
    # 3986: DSN ohne Schema (Go/MySQL): user:pw@tcp(host:port)/db, user:pw@unix(/pfad)/db
    ("url", _re.compile(r"((?<![\w.@\[-])[A-Za-z0-9_.-]{1,64}:)((?!\[GEHEIM:)[^\s\"'<>\[\]]{1,200}?)(?=@(?:tcp6?|unix|udp)\()")),
)
# Passwort-Familie (Passphrasen mit Leerzeichen, Werte mit , ; ' oder ( ): Namen, deren Wert ohne Anfuehrungszeichen bis zum
# Zeilenende reicht (ohne einen abschliessenden " #Kommentar")
_FAM_KW = (r"(?:passw(?:or)?d|passwort|kennwort|passphrase|(?<![a-z])pass(?![a-z])|(?<![a-z])pw(?![a-z])|psk|pwd)")
_FAM_NAME = (r"(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]{0,40}?" + _FAM_KW + r")(?=(?P<fn>[A-Za-z0-9_.-]{1,80}))(?P=fn)")
# Natuerliche Sprache: "Das Passwort ist ...", "mein pw ist: ...", "password is ...", "Das Passwort fuer den NAS ist ...",
# "Root-Passwort vom NAS: ...", "WLAN-Schluessel: ..." - bis zum Satz- oder Zeilenende. Zwischen Stichwort und ist/: hoechstens
# 5 Woerter (gap, je hoechstens 30 Zeichen: Laufzeit je Fundstelle begrenzt); Fuellwoerter (jetzt, noch, now, still ...)
# gehoeren zum Kopf, damit "ist jetzt X" nicht an "jetzt" (kein Wert) scheitert
_VERB = r"(?:ist|lautet|war|is|was)"
_FUELL = r"(?:(?:jetzt|noch|nun|weiterhin|immer[ \t]+noch|now|still|currently|again)[ \t]+)?"
SATZ = _re.compile(r"(?P<k>\b(?P<kw>passwort|kennwort|password|passphrase|pw|schl(?:ue|ü)ssel)"
                   r"(?P<gap>(?:[ \t]+(?!" + _VERB + r"\b)[^\s:.!?,;=\"'\[\]]{1,30}){0,5}?)"
                   r"(?:[ \t]+" + _VERB + r"\b[ \t]*:?|[ \t]*:)[ \t]*" + _FUELL + r"[\"'„“]?)"
                   r"(?P<v>(?![\s\"'“”])(?:[^\s.!?;,\"'“”]+|[.!?;,'](?![ \t]|$)|(?=(?P<sp>[ \t]+))(?P=sp)(?!$))+)", _I | _re.M)
# PIN nur mit Ziffern ("Die PIN ist 482913", "PIN-Code: 1234", "pin": 482913)
PIN = _re.compile(r"(\bpin(?:[-_]?code)?\b\"?(?:[ \t]+(?!" + _VERB + r"\b)[^\s:.!?,;=\"']{1,30}){0,3}?"
                  r"(?:[ \t]+" + _VERB + r"\b[ \t]*:?|[ \t]*[:=])[ \t]*[\"']?)(\d{4,12})(?![\d\w]|[.,]\d)", _I)
# Zugangsdaten mit Benutzer: "Zugangsdaten: admin / X", "Login: admin / X", "Zugang admin:X"
ZUGANG = _re.compile(r"(\b(?:zugangsdaten|zugang|login)\b[ \t]*:?[ \t]+[\"']?[^\s/:\"']{1,64}(?:[ \t]+/[ \t]+|:))(?![/\s])"
                     r"([^\s\"']{1,200})", _I)
# "Nimm X als Passwort", "use X as the password" (nicht "use this as password")
_ALS_NICHT = {"this", "that", "it", "them", "dies", "diese", "dieses", "diesen", "das", "es", "ihn", "sie", "den", "dem", "nur",
              "only", "just", "nichts", "nothing", "something", "etwas", "irgendwas"}
ALS = _re.compile(r"((?:^|(?<=\s))(?:nimm|nutze|verwende|benutze|use|set|try|probiere?)[ \t]+[\"'„“]?)([^\s\"'„“”]{4,200})"
                  r"([\"'“”]?[ \t]+(?:als|as)[ \t]+(?:(?:das|the|dein|your|neues?|new|mein|my)[ \t]+)?"
                  r"(?:passwort|kennwort|password|passphrase|pw)\b)", _I)
_YAML_ZEICHEN = ("|", ">", "|-", ">-", "|+", ">+")
_AUTH_SCHEMA = {"bearer", "basic", "digest", "token", "bot", "apikey", "negotiate", "ntlm"}
_ARTIKEL = {"der", "die", "das", "ein", "eine", "the", "a", "an", "mein", "my"}
# Benutzerteil einer Adresse ohne Doppelpunkt (https://TOKEN@host): nur wenn er wie ein Schluessel aussieht
URL_TOKEN = _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://)([^\s:/@\"'<>]{16,200})(?=@)", _I)
# Woerter, die nach "Passwort ist" kein Passwort sind
_KEIN_WERT = {"falsch", "richtig", "korrekt", "abgelaufen", "leer", "ungueltig", "ungültig", "gesetzt", "geaendert", "geändert",
              "nicht", "noch", "zu", "das", "der", "die", "ein", "eine", "jetzt", "dasselbe", "gleich", "wrong", "correct", "expired",
              "empty", "invalid", "set", "not", "too", "still", "the", "a", "an", "now", "same", "required", "pflicht", "optional",
              "neu", "new", "alt", "old", "geheim", "secret", "sicher", "secure", "schwach", "weak", "stark", "strong", "hier",
              "here", "unten", "oben", "below", "above", "bekannt", "known", "unbekannt", "unknown"}
# Name einer Zuweisung, deren Wert geschwaerzt wird (author/authority/Unauthorized/authorization_endpoint sind keine
# Geheimnisse, preauthorization/requires_authorization/requires-authorization/authorization.url auch nicht; 3986: genau "authorization" schon)
_NAME_KW = (r"(?:passw(?:or)?d|passwort|kennwort|passphrase|sshpass|(?<![a-z])pass(?![a-z])|(?<![a-z])pw(?![a-z])|psk|pwd|secret|geheim|"
            r"token|api[_-]?key|apikey|private[_-]?key|credential|auth(?!or)|(?<![\w.-])authorization(?![\w.-])|cookie|session[_-]?(?:id|key|secret)|salt|dsn|"
            r"conn(?:ection)?[_-]?str(?:ing)?)")
# Ganzer Bezeichner (Wortanfang, hoechstens 80 Zeichen), der ein Stichwort enthaelt. Der Bezeichner wird ueber
# (?=(?P<nm>...))(?P=nm) am Stueck genommen (wie eine atomare Gruppe): scheitert der Rest, wird nicht zurueckverfolgt
# (Laufzeit bei langen Texten). Achtung: die Gruppe nm zaehlt mit - der Wert ist darum immer die LETZTE Gruppe.
NAME = (r"(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]{0,40}?" + _NAME_KW + r")(?=(?P<nm>[A-Za-z0-9_.-]{1,80}))(?P=nm)")
_VORAB = _re.compile(r"pass|pw|psk|pwd|secret|geheim|token|api|key|private|credential|auth|cookie|session|salt|dsn|conn|"
                     r"kennwort", _I)
_TRENNER = _re.compile("[=:\uff1d\uff1a]")
_START = r"(?:^|(?<=[\s;,{():\"'|&=\x00]))"          # davor: Zeilenanfang, Trenner, grep-Ausgabe (datei:12:), "...", NUL
_GLEICH = r"\s*(?:[=\uff1d]|[:\uff1a](?!//))[ \t\u00a0\u3000]*"   # = : (auch Vollbreite), danach auch NBSP
ZUWEISUNGEN = (
    # "key": "wert" - auch offen bis zum Zeilenende (abgeschnittene Ausgabe: "api_key": "pLIix6ME)
    ("wert", _re.compile(r"(\"" + NAME + r"\"\s*:\s*\")((?:[^\"\\\n]|\\.){1,4000})(?=\"|$)", _I | _re.M)),
    ("wert", _re.compile(r"('" + NAME + r"'\s*:\s*')([^'\n]{1,4000})(?=')", _I)),
    # JSON in JSON ({\"password\":\"x\"})
    ("wert", _re.compile(r"((?<!\\)\\{1,8}\"" + NAME + r"\\{1,8}\"\s*:\s*\\{1,8}\")([^\\\"\n]{1,4000})(?=\\)", _I)),
    # KEY=wert / key: wert (ein Durchlauf, Faelle in zuw_haupt): Wert in Anfuehrungszeichen ganz (auch Passphrasen mit
    # Leerzeichen), App-Passwort "abcd efgh ijkl mnop", sonst bis zum naechsten Trenner
    ("haupt", _re.compile(r"(?P<k>" + _START + r"(?:export\s+|\$env:)?" + NAME + _GLEICH + r")(?:\"(?P<dq>[^\"\n]{1,400})(?=\")|"
                          r"'(?P<sq>[^'\n]{1,400})(?=')|(?P<app>[a-z]{4}(?: [a-z]{4}){3})\b|(?P<o>[\"']?)(?P<v>[^\s\"',;(=][^\s\"',;]*))",
                          _I | _re.M)),
    ("wert", _re.compile(r"(\bset\s+-x\s+" + NAME + r"[ \t]+[\"']?)([^\s\"',;]+)", _I)),
    ("wert", _re.compile(r"(\bauth\s*=\s*\(\s*[\"'][^\"'\n]*[\"']\s*,\s*[\"'])([^\"'\n]{1,400})(?=[\"'])", _I)),   # auth=('u', 'pw')
    # Beschriftete Zeilen: TOTP-Schluessel (wie main; Erweiterungen TOTP-Secret/OTP/2FA -> Folgeticket), Wiederherstellungscodes
    ("wert", _re.compile(r"((?:geheime[rs]?[ \t]+schl(?:ü|ue)ssel|setup-?key|secret[ \t]+key|totp[ \t]+secret)[ \t]*:[ \t]*)"
                         r"([A-Za-z0-9][A-Za-z0-9 ]{7,120}[A-Za-z0-9])", _I)),
    ("wert", _re.compile(r"((?:recovery|backup|wiederherstellungs?)[- ]?codes?[ \t]*:?[ \t]*\r?\n)"
                         r"([ \t]*(?:[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12})+|(?=[A-Za-z]{0,11}\d)[A-Za-z0-9]{4,12}(?:[ \t](?=[A-Za-z]{0,11}\d)[A-Za-z0-9]{4,12})*)[ \t]*(?:\r?\n[ \t]*(?:[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12})+|(?=[A-Za-z]{0,11}\d)[A-Za-z0-9]{4,12}(?:[ \t](?=[A-Za-z]{0,11}\d)[A-Za-z0-9]{4,12})*)[ \t]*)*)(?=\r?\n|$)", _I)),   # 3986: 8241 6290; letzter Umbruch bleibt
)
# Passwort-Familie ohne Anfuehrungszeichen: der Wert reicht bis zum Zeilenende (laeuft vor "haupt" auf denselben Zeilen);
# nicht bei "== x" (Vergleich; password==X ohne Leerzeichen gilt als Wert), | > (YAML-Block, eigene Regel) und Werten in
# Anfuehrungszeichen (die nimmt "haupt" ganz) - fehlt das schliessende Anfuehrungszeichen (abgeschnitten, Tippfehler), reicht
# der Wert bis zum Zeilenende (oq/of). Vor einer weiteren Zuweisung in derselben Zeile (password=x host=db, Environment=A=1
# B=2) endet der Wert. Ohne Rueckverfolgung (Leerzeichen am Stueck, gierig): der Wert endet genau vor dem Ende-Zeichen
# (Laufzeit linear).
FAMILIE = _re.compile(r"(?P<k>" + _START + r"(?:export\s+|\$env:)?" + _FAM_NAME + _GLEICH + r")"
                      r"(?:(?P<v>(?![\"'|>\s])(?!=(?:[\s=]|$))(?:[^\s]+|(?=(?P<sp>[ \t]+))(?P=sp)(?![#\n]|$|[A-Za-z_][A-Za-z0-9_.-]{0,40}=))+)"
                      r"|(?P<oq>[\"'])(?![ \t])(?=(?P<of>[^\"'\n]+))(?P=of)(?=\n|$))", _I | _re.M)
# Mehrzeilige Werte: YAML-Block (password: | bzw. >, die eingerueckten Folgezeilen), TOML """...""", "Passwort:" mit dem
# Wert allein in der naechsten Zeile
YAML_BLOCK = _re.compile(r"(^(?P<ind>[ \t]{0,40})(?:-[ \t]+)?" + NAME + r"[ \t]*:[ \t]*[|>][+-]?\d?[ \t]*\n)"
                         r"((?:(?P=ind)[ \t]+\S[^\n]*(?:\n|$))+)", _I | _re.M)   # 3986: wie main (Kommentar/Leerzeilen/Listenspalte -> Folgeticket)
TOML_BLOCK = _re.compile(r"(" + NAME + r"[ \t]*=[ \t]*(?P<q>\"\"\"|'''))([^\x00]{1,4000}?)(?=(?P=q))", _I)
NAECHSTE_ZEILE = _re.compile(r"(\b(?:passwort|kennwort|password|passphrase|pw|pass)[ \t]*:[ \t]*\n[ \t]*)([^\s]{4,200})[ \t]*$",
                             _I | _re.M)                # 3986: wie main (Erweiterungen "ist"/CRLF -> Folgeticket)
# Vorpruefung (Laufzeit): eine Regel laeuft nur, wenn eines dieser Woerter (klein) im Text steht - in der Reihenfolge der
# Listen; None = immer. Die Woerter sind Pflichtteile der jeweiligen Regel.
_TORE_BLOECKE = (("-----begin",), ("putty-user-key",), ("age-secret-key",))
_TORE_TOKENS = {"github": ("gh", "github_pat"), "anthropic": ("sk-ant",), "openai": ("sk-",), "slack": ("xox", "xapp", "hooks.slack"),
                "aws": ("akia", "asia", "agpa", "aida", "aroa", "anpa"), "google": ("aiza",), "gitlab": ("glpat",),
                "huggingface": ("hf_",), "npm": ("npm_",), "stripe": ("_live_", "_test_"), "sendgrid": ("sg.",),
                "telegram": (":aa",), "jwt": ("eyj",), "saga": ("_",), "hash": ("$",)}
_TORE_KOEPFE = (("authoriz",), ("bearer",), ("cookie",), ("x-",), ("-u",), ("://",), ("?", "&"),
                ("pass", "pw", "secret", "token", "key", "psk", "pin", "puk"), ("sshpass",), ("mysql", "mariadb", "7z"),
                ("login", "mongo", "usermod", "useradd"), ("zip", "mosquitto"), ("redis-cli",), ("passw", "pubkey", "cryptsetup", "sudo", "kinit", "smbclient", "pass", "load-key", "htdigest", "stdin"),
                ("chpasswd",), ("<<<",), ("ldap",), ("%",), ("htpasswd",), ("nmcli",), ("wpa_passphrase",), ("rclone",), ("-pass",), ("'",),
                ("login",), ("password",), (":",), ("@tcp", "@unix", "@udp"))
_TORE_ZUW = (('"',), ("'",), ('\\"',), None, ("set",), ("auth",), ("schl", "key", "totp"), ("code",))
# Markdown-Tabelle | DB_PASSWORD | x |: nur Werte, die nach Passwort aussehen (mindestens 6 Zeichen, zwei Zeichenklassen)
TABELLE = _re.compile(r"(\|[ \t]*" + NAME + r"[ \t]*\|[ \t]*)([^\s|]{6,400})", _I)
# Token-Anfang am Schnitt (abgeschnittene Ausgabe): der Rest hinter dem Praefix wird geschwaerzt - auch ohne Wortgrenze
# davor (xxxghp_...); gesucht wird nur im Ende vor der Kante (SCHNITT_FENSTER, Laufzeit)
_SCHNITT_TOKEN = _re.compile(r"(?:gh[pousr]_|github_pat_|sk-|glpat-|xox[abprse]-|xapp-|hf_|npm_|AKIA|ASIA|AIza|eyJ|SG\.|"
                             r"(?:sga|sgo|hkd|hk|sgr)_)[A-Za-z0-9_.-]*$")
_SCHNITT_WERT = _re.compile(r"(" + NAME + r"[\"']?" + _GLEICH + r"[\"']?|--(?:password|passwd|pass|token|secret|api-key|apikey)"
                            r"[ \t=]+)([^\s\"']+)$", _I)
SCHNITT = "[… "                                     # Beginn der Kuerzungsmarke (kopf_ende, kuerzen)
SCHNITT_FENSTER = 2000
_MARKE_ENDE = _re.compile(r"\[GEHEIM:[a-z]+\][ \t]*$")


def schnitt(s, ende=False):
    """Nach dem Kuerzen: ein offener Wert vor einer Schnittkante (Kuerzungsmarke; mit ende=True auch das Textende) wird
    geschwaerzt - z. B. ein Token, von dem nur der Anfang stehen blieb. -> (Text, Anzahl)."""
    if not s:
        return s or "", 0
    n = 0
    teile = s.split("\n" + SCHNITT)
    for i, t in enumerate(teile):
        if i < len(teile) - 1 or ende:
            o = max(0, len(t) - SCHNITT_FENSTER)
            f = t[o:]
            if _MARKE_ENDE.search(f):                   # endet schon mit einer Marke ([GEHEIM:wert] ist kein Wert)
                continue
            m = _SCHNITT_TOKEN.search(f)
            if m and len(m.group(0)) >= 4:
                teile[i] = t[:o + m.start()] + _marke("schnitt")
                n += 1
                continue
            m = _SCHNITT_WERT.search(f)
            v = m.group(m.re.groups) if m else None
            if m and v and not _ist_platzhalter(v) and not v.startswith("[GEHEIM:"):
                teile[i] = t[:o + m.start(m.re.groups)] + _marke("schnitt")
                n += 1
    return ("\n" + SCHNITT).join(teile), n
# Werte, die keine Geheimnisse sind (Platzhalter, Variablen, Zaehler wie "tokens: 1234")
_PLATZHALTER = _re.compile(r"^(?:\*+|x{3,}|\.{3}|…|<[^>]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|%\(?[A-Za-z_]*\)?s?|null|none|nil|true|"
                           r"false|yes|no|ja|nein|undefined|redacted|\[geheim:[a-z]+\]|changeme|\d{1,3})$", _I)
_ZAEHLER = _re.compile(r"tokens\W*$|_tokens$|^max_tokens|(?<!ac)count|anzahl|_ms$|_len$|[_-](?:ttl|timeout|port|size|length|lifetime|"
                      r"age|days|hours|minutes|seconds|secs?|expir\w*|version|id)\W*$", _I)
_ENV_ZEILE = _re.compile(r"^[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*[\"']?([^\s\"']*)[\"']?[ \t]*$", _re.M)
_KANDIDAT = _re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{32,}(?![A-Za-z0-9+/=_-])")
_HEX = _re.compile(r"^[0-9a-fA-F]+$")
_HASH_VOR = _re.compile(r"(?:sha(?:1|224|256|384|512)|md5|digest|hash|commit|checksum|prüfsumme|pruefsumme|etag|oid)\W{0,3}$", _I)
# Zeichen ohne Breite nur ZWISCHEN ASCII-Zeichen (zerreissen sonst Tokens); Emoji-ZWJ und ZWNJ in Fremdschriften bleiben
_UNSICHTBAR = _re.compile("(?<=[\x21-\x7e])[\u00ad\u180e\u200b\u200c\u200d\u2060-\u2064\ufeff]{1,8}(?=[\x21-\x7e])")   # 3986: auch U+00AD
# Lange Hex-Werte und UUIDs neben einem Schluesselwort (Token, Secret, Key, Passwort) ohne Hash-Kontext
_HEX_UUID = _re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_KW = _re.compile(r"token|secret|key(?!board|word|note|frame|stroke|press|down|up|event|map|pad)|passw|kennwort|geheim", _I)
_HEX_HASHWORT = _re.compile(r"sha\d|sha-|\bsha\b|md5|blake|digest|commit|integrity|hash|checksum|prüfsumme|pruefsumme|etag|\boid\b|"
                            r"revision|\brev\b|merge|tree|parent", _I)
_DATEN = _re.compile(r"data:[a-z]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", _I)
# Werkzeugaufrufe, deren AUSGABE ganz ersetzt wird (Dateien mit Zugangsdaten, Schluesselbund, Umgebung)
SENSIBLE_DATEI = _re.compile(r"(?:^|[\s/\"'=])(?:\.env(?:\.[\w.-]+)?|[\w.-]*\.(?:pem|key|p12|pfx|jks|keystore|kdbx)|id_(?:rsa|dsa|ecdsa|"
                             r"ed25519)(?!\.pub)|(?=[\w.-]*?credentials)(?=(?P<cr>[\w.-]*))(?P=cr)|[\w.-]*secrets?(?:\.[\w]+)?|\.netrc|\.pgpass|\.npmrc|"
                             r"\.pypirc|\.git-credentials|kubeconfig|\.kube/config|hooks\.json|htpasswd|shadow|token)"
                             r"(?=$|[\s\"';|&)])", _I)
# Befehle, deren AUSGABE ganz ersetzt wird: (Pflichtwort fuer die Vorpruefung, Muster)
SENSIBLE_BEFEHL = tuple((w, _re.compile(p, _I | _re.M)) for w, p in (
    ("printenv", r"\bprintenv\b"), ("env", r"(?:^|[;&|]\s*)env\s*(?:$|[;&|])"), ("set", r"\bset\s*$"),
    ("declare", r"\bdeclare\s+-x\b"), ("export", r"\bexport\s+-p\b"),
    ("pass", r"(?:^|[;&|(]\s*|\bsudo\s+)(?:pass|gopass)\s+(?!(?:ls|list|find|search|grep|init|insert|generate|rm|mv|cp|git|"
             r"edit|help|version|--help|-h)\b)\S|\bgopass\s+show\b|\bpass\s+show\b"),
    ("bw", r"\bbw\s+(?:get|unlock|export)\b|\brbw\s+(?:get|unlock)\b"), ("secret-tool", r"\bsecret-tool\s+lookup\b"),
    ("/run/secrets/", r"/run/secrets/"), ("op", r"\bop\s+(?:read|item\s+get)\b"), ("vault", r"\bvault\s+(?:kv\s+get|read)\b"),
    ("docker", r"\bdocker\s+secret\b"), ("systemd-creds", r"\bsystemd-creds\s+(?:cat|decrypt)\b"),
    ("generate-access-token", r"\bgenerate-access-token\b"), ("/api/setup-keys", r"/api/setup-keys\b")))
# Befehle mit einem Argument irgendwo dahinter (gpg ... -d): (Pflichtwort, Befehlswort, Argument). Gesucht wird das
# Argument; das Befehlswort muss in derselben Zeile hoechstens FENSTER Zeichen davor stehen (_vor_wort: jeder Bereich
# einmal durchsucht, Laufzeit linear - ein Muster "gpg[^\n]*-d" waere bei vielen "gpg" in einer Zeile quadratisch)
FENSTER = 300
SENSIBLE_FENSTER = tuple((w, _re.compile(a, _I), _re.compile(b, _I)) for w, a, b in (
    ("security", r"\bsecurity\s{1,10}find-(?:generic|internet)-password\b", r"\s-[a-zA-Z]{0,8}w"),
    ("gpg", r"\bgpg2?\b", r"--export-secret|\s--decrypt\b|\s-[a-zA-Z]{0,8}d\b"),
    ("kubectl", r"\bkubectl\b", r"\bsecrets?\b"), ("age", r"\bage\b", r"\s(?:-d|--decrypt)\b"),
    ("sops", r"\bsops\b", r"\s(?:-d|--decrypt|exec-env)\b"), ("docker", r"\bdocker\s{1,10}exec\b", r"\benv\b"),
    ("pveum", r"\bpveum\b", r"\btoken\s{1,10}add\b"), ("pvesh", r"\bpvesh\b", r"/token/")))


def _vor_wort(s, m, wort, st):
    """Steht wort in derselben Zeile hoechstens FENSTER Zeichen vor dem Treffer m? st = [bis]: bis dahin wurde schon ohne
    Erfolg gesucht (Treffer kommen der Reihe nach) - so wird jeder Bereich hoechstens einmal durchsucht."""
    p_ = m.start()
    a_ = max(p_ - FENSTER, s.rfind("\n", max(0, p_ - FENSTER), p_) + 1)
    von = max(a_, st[0] - 60)
    if von < p_ and wort.search(s, von, p_):
        st[0] = 0
        return True
    st[0] = p_
    return False


# Passwortdateien (/etc/restic/pw, ~/.borg-passphrase, ~/.vault-token, passwords.txt): nur Pfade (mit / . oder ~), keine
# Quelltexte (password_reset.py) und kein blosses Wort (grep password)
_PW_DATEI = _re.compile(r"(?:^|[\s\"'=])((?:~|\.{1,2})?/?(?:[\w.-]{1,100}/){0,30}"
                        r"(\.?[\w.-]{0,60}(?:passw(?:or)?d|passphrase|vault-token)[\w.-]{0,60}|pw|[\w-]{1,60}\.pw))"
                        r"(?=$|[\s\"';|&)<>])", _I)
_CODE_ENDUNG = {"py", "js", "ts", "tsx", "jsx", "mjs", "cjs", "swift", "kt", "java", "go", "rs", "rb", "php", "c", "h", "cc",
                "cpp", "cs", "md", "html", "css", "scss", "vue", "svelte", "sh", "bash", "zsh", "po", "pot", "xml", "lock"}
# Schreibziel eines Befehls (Umleitung > >> oder tee) und Pfadzeilen (Write/Edit: die Zeile mit dem Pfad)
_ZIEL = _re.compile(r"(?:>>?|\btee\b(?:[ \t]+-[a-zA-Z]{1,8}){0,4})[ \t]*(\"[^\"\n]{1,300}\"|'[^'\n]{1,300}'|[^\s;|&<>()\"']{1,300})")
_PFADZEILE = _re.compile(r"(?:~|\.{0,2}/|[A-Za-z]:\\|[\w.-]{1,100}/)\S{0,500}")
SCHREIBEN = ("Write", "Edit", "MultiEdit", "NotebookEdit")    # Werkzeuge, die eine Datei schreiben (Eingabe = Inhalt)


def _pw_datei(s):
    for m in _PW_DATEI.finditer(s or ""):
        p_, d_ = m.group(1), m.group(2)
        endung = d_.rsplit(".", 1)[1].lower() if "." in d_.lstrip(".") else ""
        if ("/" in p_ or p_.startswith((".", "~")) or "." in d_) and endung not in _CODE_ENDUNG:
            return True
    return False


def datei_sensibel(pfad):
    """Ist ein Pfad eine Datei mit Zugangsdaten (.env, Schluessel, .netrc, Passwortdatei ...)?"""
    return bool(pfad) and bool(SENSIBLE_DATEI.search(pfad) or _pw_datei(pfad))


def schreib_ziel(name, text):
    """Schreibt ein Werkzeugaufruf in eine sensible Datei? -> deren Pfad, sonst "". Write/Edit/...: die erste nicht leere
    Zeile und jede Zeile, die nur ein Pfad ist; andere (Bash): Umleitung > >> oder tee in so eine Datei."""
    if not text:
        return ""
    if name in SCHREIBEN:
        erste = True
        for z in text.split("\n", 50)[:50]:
            z = z.strip()
            if not z:
                continue
            if (erste or _PFADZEILE.fullmatch(z)) and datei_sensibel(z):
                return z
            erste = False
        return ""
    for m in _ZIEL.finditer(text):
        z = m.group(1).strip("\"'")
        if datei_sensibel(z):
            return z
    return ""


def sensibel_schreiben(name, text):
    """Schreibt ein Werkzeugaufruf in eine sensible Datei (.netrc, .env, Schluessel, Passwortdatei ...)? Dann wird die
    Eingabe ganz ersetzt (nur der Pfad bleibt)."""
    return bool(schreib_ziel(name, text))


def entropie(s):
    """Shannon-Entropie je Zeichen (Bit)."""
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * _math.log2(c / n) for c in (s.count(x) for x in set(s)))


def _klassen(s):
    return sum((any(c.islower() for c in s), any(c.isupper() for c in s), any(c.isdigit() for c in s)))


def _wie_geheim(v):
    """Sieht ein Wert nach Passwort aus? Ab 3 Woertern (Passphrase), ab 10 Zeichen, reine Ziffern ab 4 Stellen, gemischt
    (zwei Zeichenklassen) oder mit Sonderzeichen. Fuer Saetze mit schwachem Stichwort (der ganze Wert wird bewertet)."""
    v = v.strip().rstrip(".,;:!?")
    if len(v.split()) >= 3:
        return True
    if v.isdigit():
        return len(v) >= 4
    return len(v) >= 10 or _klassen(v) >= 2 or any(not c.isalnum() and not c.isspace() for c in v)


def _ist_platzhalter(v):
    return not v or bool(_PLATZHALTER.match(v.strip()))


_MARKEN = _re.compile(r"(?:\[GEHEIM:[a-z]+\][ \t]*)+")


# Go-Testausgabe ("--- PASS: TestX (0.01s)"): der Name PASS mit Doppelpunkt ist dort kein Passwort. Nur dann ausgenommen,
# wenn der ganze Wert Testname und Dauer ist - PASS=..., PASS: wort bleiben geschwaerzt
_TESTNAME = _re.compile(r"Test\w*(?:/\S+)?\s+\(\d+(?:\.\d+)?\s?s(?:econds?)?\)\s*")


def _go_test(m, gruppe, v):
    """PASS: mit vollstaendigem Testnamen und Dauer (--- PASS: TestX/fall (0.01s)) - sonst ist es ein Passwort."""
    if m.group(gruppe) != "PASS" or "=" in m.group("k") or "\uff1d" in m.group("k"):
        return False
    st = m.end("k")
    return bool(_TESTNAME.fullmatch(m.string[st:st + 300].split("\n", 1)[0]))      # Rest der Zeile (haupt nimmt nur ein Wort)


_VERWEIS = _re.compile(r"(?:env|file|fd):\S|stdin$")


def _marken_vorn(v):
    """-> (Marken am Anfang des Werts samt Leerzeichen, Rest). Ein Wert wird nur uebersprungen, wenn er ganz aus Marken
    besteht; sonst bleiben die Marken vorn stehen und der Rest wird geschwaerzt."""
    m = _MARKEN.match(v)
    return (m.group(0), v[m.end():]) if m else ("", v)


def _nur_marken(v):
    """Besteht ein Wert nur aus Ersatzmarken (schon geschwaerzt)?"""
    return bool(_MARKEN.fullmatch(v.strip()))


def _zufaellig(v, mindest=16):
    """Sieht ein Wert nach Zufallsschluessel aus (lang, gemischt, hohe Entropie)?"""
    return len(v) >= mindest and _klassen(v) >= 2 and entropie(v) >= 3.5


def sensible_quelle(eingabe):
    """Werkzeug-Eingabe (Befehl, Pfad) -> True, wenn die Ausgabe ganz ersetzt werden muss."""
    if not eingabe:
        return False
    if SENSIBLE_DATEI.search(eingabe) or _pw_datei(eingabe):
        return True
    low = eingabe.lower()
    if any(w in low and rx.search(eingabe) for w, rx in SENSIBLE_BEFEHL):
        return True
    for w, wort, arg in SENSIBLE_FENSTER:
        if w in low:
            st = [0]
            if any(_vor_wort(eingabe, m, wort, st) for m in arg.finditer(eingabe)):
                return True
    return False


def _varianten(v):
    out = {v, _quote(v, safe=""), _quote_plus(v)}
    try:
        out.add(_b64.b64encode(v.encode()).decode().rstrip("="))
    except Exception:  # noqa: BLE001
        pass
    return [x for x in out if len(x) >= BEKANNT_MIN]


_VOLL = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}         # Vollbreite -> ASCII (gleiche Laenge)
_VOLL_RX = _re.compile("[\uff01-\uff5e]")
# wie _UNSICHTBAR, aber auch neben Vollbreite-Zeichen: vor der ASCII-Pruefung entfernt, damit Original und ASCII-Form
# gleich lang bleiben (sonst kam die ASCII-Form ungeschwaerzt zurueck)
_UNSICHTBAR_V = _re.compile("(?<=[\x21-\x7e\uff01-\uff5e])[\u00ad\u180e\u200b\u200c\u200d\u2060-\u2064\ufeff]{1,8}"
                            "(?=[\x21-\x7e\uff01-\uff5e])")


_ERSATZ_RX = _re.compile(r"(\[GEHEIM:[a-z]+\]|\[Daten\])")


def _zurueck(orig, ascii_, erg):
    """Ergebnis der ASCII-Form auf die Originalform zurueckfuehren: Ersatzmarken bleiben, alles andere wird aus dem
    Original genommen (Vollbreite, CJK-Satzzeichen bleiben erhalten). Die Teile zwischen den Marken stehen in der ASCII-Form
    in derselben Reihenfolge (gleiche Laenge wie das Original); fehlt einer (z. B. Zeichen ohne Breite entfernt) -> None.
    In ASCII-Form ist das Ergebnis immer gleich erg: es kann nichts enthalten, was erg geschwaerzt hat."""
    out, pos = [], 0
    for i, teil in enumerate(_ERSATZ_RX.split(erg)):
        if i % 2:
            out.append(teil)
        elif teil:
            j = ascii_.find(teil, pos)
            if j < 0:
                return None
            out.append(orig[j:j + len(teil)])
            pos = j + len(teil)
    return "".join(out)


# 3992: YAML-Blockkopf (auch Listeneintrag, Einzugsziffer, Kommentar); den Block dazu bestimmt _yaml_bloecke. Laeuft NACH
# den Mustern; die haben einen Kopf mit Einzugsziffer (|2) als Wert ersetzt, dann steht dort die Marke
_YAML_ANFANG = r"^(?P<ind>[ \t]{0,40})(?P<li>-[ \t]+)?" + NAME + r"[ \t]*:[ \t]*"
_YAML_ENDE = r"[ \t]*(?:#[^\n]*)?\r?\n"
YAML_KOPF = _re.compile(_YAML_ANFANG + r"[|>][+-]?\d?[+-]?" + _YAML_ENDE, _I | _re.M)
YAML_KOPF_MARKE = _re.compile(_YAML_ANFANG + r"(?:[|>][+-]?\d?[+-]?|\[GEHEIM:wert\])" + _YAML_ENDE, _I | _re.M)
_YAML_ZIFFER = _re.compile(r":[ \t]*[|>][+-]?\d")
# 3992: TOTP-/OTP-/2FA-Schluessel mit Beschriftung: Base32-Gruppen in Grossbuchstaben (nie der Rest des Satzes), auch hinter
# einer alten Marke
TOTP = _re.compile(r"(?i:\b(?:totp|otp|2fa|mfa)[ _-]?(?:seed|secret|key|schl(?:ue|ü)ssel)[ \t]*:[ \t]*(?:\\{0,8}[\"'])?)"
                   r"(?P<m>\[GEHEIM:[a-z]+\][ \t]{0,8}(?:\\{0,8}[\"'])?)?"
                   r"(?P<v>[A-Z0-9]{4,128}(?:(?: {1,8}|-|\\{1,4}t)[A-Z0-9]{4,128}){0,31}(?:[ -][A-Z0-9]{1,3}(?=\\{0,8}[\"']))?)(?![A-Za-z0-9]|[ \t]*[:=\uff1a\uff1d])")   # nie ein Stichwort ("PASS:") mitnehmen


# Der Treffer ist nur das Ende einer Ersatzmarke ("[GEHEIM:" + "wert]`,"): nicht zerschneiden (sonst aendert ein zweiter
# Lauf den Text)
_MARKENREST = _re.compile(r"[a-z]+\](?:\\+[nrt\"']|[^\w\\])*\\*")


def _markenrest(m, g):
    return m.string.endswith("[GEHEIM:", 0, m.start(g)) and bool(_MARKENREST.fullmatch(m.group(g)))


# --- Befehlszeilen (3419, 3992): ein kleiner Zerleger (Anfuehrungszeichen, Maskierung auch mehrfach, Zeilenfortsetzung,
# Pipe, Heredoc) und darauf eine Tabelle "Werkzeug, Option bzw. Position -> geheim". Zerlegt wird ab dem Werkzeugnamen, denn
# der Text davor ist beliebig (Prosa, JSON). Im Zweifel endet das Kommando (dann greifen nur die Muster). Ersetzt wird
# ausschliesslich der Wert selbst.
_BZ_MAX = 500                       # hoechstens so viele Zeichen je Kommando (Laufzeit linear)
_BZ_WOERTER = 40
_BZ_TRENNER = ("", " ", "\t", "\r", "\n", ";", "|", "&", "<", ">", "(", ")", '"', "'", "`")
# zwischen Woertern: Leerraum, Zeilenfortsetzung (roh oder JSON-maskiert: \\ \\ \\ n), JSON-Tabulator
_BZ_LEER = _re.compile(r"(?:[ \t]+|\\\r?\n|(?<!\\)(?:\\{3}(?:r\\)?|\\{6}(?:r\\\\)?)n|(?<!\\)\\{1,4}t)+")
_BZ_ENDE = _re.compile(r"\r?\n|(?<!\\)(?:\\{4}|\\{1,2})[rn]")          # Zeilenende, auch als JSON-Text
_BZ_OP = _re.compile(r"\|\||&&|<<<|<<-?|<\(|>>|>&|[|;&<>()]")
_BZ_STUECK = _re.compile(r"(?:[^\s\"'|;&<>()\\`]|&(?!&))+")
_BZ_Q = _re.compile(r"\\{0,8}[\"']")
_BZ_KURZ = _re.compile(r"-[A-Za-z]{1,6}")
_BZ_WERKZEUG = _re.compile(
    r"(?:(?<![A-Za-z0-9_.-])|(?<=\\n))(curl|sudo|doas|ssh-keygen|ipmitool|racadm|snmp(?:walk|get|bulkwalk|set|getnext|table)|"
    r"keytool|jarsigner|redis-cli|valkey-cli|lftp|https?|sendemail|twine|openssl|rabbitmqctl|mosquitto_passwd|hass|rclone|mcli|"
    r"mc|vault|p?npm|aws|echo|printf|yes|cat|passwd|chpasswd|smbpasswd|vncpasswd|mkpasswd|htpasswd|htdigest|kinit|"
    r"cryptsetup|smbclient|wg|pass|zfs|pveum|gh|docker|podman|helm)(?=[ \t\\]|<<)")
# Werkzeug -> {Option: was davon geheim ist: "" alles, ":" bzw. "," nach dem ersten Trenner, "pass:" nach diesem Vorsatz}
_BZ_SNMP = {"-c": "", "-A": "", "-X": ""}
_BZ_KEYTOOL = {"-" + q + a: "" for q in ("", "src", "dest") for a in ("storepass", "keypass")}
_BZ_OPTIONEN = {
    "curl": {"-u": ":", "--user": ":", "-U": ":", "--proxy-user": ":", "--oauth2-bearer": ""},
    "ssh-keygen": {"-N": "", "-P": ""}, "ipmitool": {"-P": ""}, "racadm": {"-p": ""},
    "snmpwalk": _BZ_SNMP, "snmpget": _BZ_SNMP, "snmpbulkwalk": _BZ_SNMP, "snmpset": _BZ_SNMP, "snmpgetnext": _BZ_SNMP,
    "snmptable": _BZ_SNMP, "keytool": _BZ_KEYTOOL, "jarsigner": _BZ_KEYTOOL,
    "redis-cli": {"-a": ""}, "valkey-cli": {"-a": ""}, "lftp": {"-u": ","}, "http": {"-a": ":", "--auth": ":"},
    "https": {"-a": ":", "--auth": ":"}, "sendemail": {"-xp": ""}, "twine": {"-p": ""},
    "openssl": {"-pass": "pass:", "-passin": "pass:", "-passout": "pass:"},
}
_BZ_BUENDEL = ("curl", "ssh-keygen")              # Kurzoptionen gebuendelt: curl -su X
# Woerter, die an einer Wertstelle stehen koennen und keines sind (Prosa, Unterbefehle, SNMP-Vorgaben)
_BZ_KEIN = {"-", "public", "private", "sets", "option", "flag", "is", "to", "for", "and", "or", "und", "oder", "setzt",
            "ist", "change_password", "add_user", "login", "with", "mit", "y", "n"}
_BZ_STDIN = {"passwd", "chpasswd", "smbpasswd", "vncpasswd", "mkpasswd", "kinit", "cryptsetup", "smbclient", "htdigest"}
_BZ_STDIN2 = {("openssl", "passwd"), ("wg", "pubkey"), ("pass", "insert"), ("zfs", "load-key"), ("pveum", "passwd")}
_BZ_STDIN_OPT = {"--password-stdin", "--passwd-on-stdin", "--passphrase-fd", "--with-token"}
_BZ_MARKE_Q = _re.compile(r"\[GEHEIM:[a-z]+\]\\{0,8}[\"']")
_BZ_LESER = _re.compile(r"sudo|doas|passwd|kinit|cryptsetup|smbclient|htdigest|pubkey|insert|load-key|--password-stdin|"
                        r"--passwd-on-stdin|--passphrase-fd|--with-token")
_BZ_PROZESS = _re.compile(r"-{1,2}[A-Za-z-]{0,30}(?:password|passwd|passphrase|passin|secret|token)[A-Za-z-]{0,30}"
                          r"(?:[ \t]*=[ \t]*|[ \t]+)(?:file:)?<\($")


def _bz_zu(s, i, q, grenze):
    """Ende des zu q passenden schliessenden Anfuehrungszeichens (gleich viele Backslashes) in derselben Zeile, sonst None."""
    p_ = s.find(q, i, grenze)
    while p_ >= 0 and p_ > i and s[p_ - 1] == "\\":
        p_ = s.find(q, p_ + 1, grenze)
    if p_ < 0 or s.find("\n", i, p_) >= 0 or (q == "'" and s.find('","', i, p_) >= 0):
        return None
    return p_ + len(q)


def _bz_wort(s, a, grenze):
    """Ende des Worts ab a (a, wenn dort keines beginnt)."""
    j = a
    m = _BZ_Q.match(s, a)
    if m:
        e = _bz_zu(s, m.end(), m.group(0), grenze)
        if e is None or s[m.end():m.end() + 1] in (",", "}", ":", "]"):     # Ende einer JSON-Zeichenkette
            return a
        j = e
    while j < grenze:
        m = _BZ_STUECK.match(s, j, grenze)
        if m:
            j = m.end()
            continue
        m = _BZ_Q.match(s, j)
        if m:
            if j > a and (s[j - 1] in "=:,%" or _BZ_KURZ.fullmatch(s, a, j)):       # pass:"a b", bob:'x', -p"x y"
                e = _bz_zu(s, m.end(), m.group(0), grenze)
                if e is not None:
                    j = e
                    continue
            if len(m.group(0)) > 1 and s[m.end():m.end() + 1] not in ("", " ", "\t", "\r", "\n", ",", "}", "]"):
                j = m.end()                                 # maskiertes Zeichen mitten im Wort (Mai\"x)
                continue
            break
        if s[j] == "`":                                      # schliessender Backtick (Markdown, `...`) beendet das Wort
            if s[j + 1:j + 2] in ("", " ", "\t", "\r", "\n", ".", ",", ";", ":", ")", "]", "}"):
                break
            j += 1
            continue
        if s[j] != "\\":
            break
        k = j + 1
        while k < grenze and s[k] == "\\":
            k += 1
        if k >= grenze or s[k] in "nrt\r\n":                # \n, \t, Zeilenfortsetzung
            break
        j = k + 1                                           # \$ \& \Leerzeichen
    return j


def _bz_kommando(s, i, bis=None):
    """Ein einfaches Kommando ab i -> (Woerter [(a, e)], Ende, Trenner). Umleitungen samt Ziel werden uebergangen."""
    w, j, grenze, ziel = [], i, min(len(s), i + _BZ_MAX, len(s) if bis is None else bis), False
    while j < grenze and len(w) < _BZ_WOERTER:
        m = _BZ_LEER.match(s, j)
        if m:
            j = m.end()
            continue
        m = _BZ_ENDE.match(s, j)
        if m:
            return w, j, "\n"
        m = _BZ_OP.match(s, j)
        if m:
            if m.group(0) in (">", ">>", ">&"):
                j, ziel = m.end(), True
                continue
            return w, j, m.group(0)
        e = _bz_wort(s, j, grenze)
        if e <= j or (e >= grenze and grenze == i + _BZ_MAX and s[e:e + 1] not in _BZ_TRENNER):
            break                                            # an der Laengengrenze abgeschnitten: nie einen halben Wert ersetzen
        if not ziel:
            w.append((j, e))
        j, ziel = e, False
    return w, j, ""


def _bz_innen(s, a, e):
    """Wert ohne umschliessende (auch maskierte) Anfuehrungszeichen."""
    m = _BZ_Q.match(s, a, e)
    if m and e - a >= 2 * len(m.group(0)) and s.endswith(m.group(0), a, e):
        return a + len(m.group(0)), e - len(m.group(0))
    return a, e


def _bz_ok(v):
    """Ist das an einer Wertstelle wirklich ein Wert (kein Verweis, keine Variable, kein Platzhalter)?"""
    if _nur_marken(v.strip("\\\"')},;")):                 # schon geschwaerzt (ein Rest neben einer Marke zaehlt)
        return False
    # "<<<" im Wert oder Anfuehrungszeichen direkt hinter einer Marke: Grenzen unklar -> nichts anfassen
    return (0 < len(v) <= 400 and "<<<" not in v and not _BZ_MARKE_Q.search(v) and not v.startswith(("$", "-", "@", "<", "\\\"$", "\"$"))
            and not _ist_platzhalter(v) and not _VERWEIS.match(v) and v.casefold().rstrip(".!?:,") not in _BZ_KEIN | _KEIN_WERT)


def _bz_wert(s, a, e, art, out):
    a, e = _bz_innen(s, a, e)
    if art in (":", ","):
        p_ = s.find(art, a, e)
        if p_ < 0:
            return
        a, e = _bz_innen(s, p_ + 1, e)
    elif art == "pass:":
        if not s.startswith(art, a, e):
            return
        a, e = _bz_innen(s, a + len(art), e)
    if _bz_ok(s[a:e]):
        out.append((a, e))


def _bz_name(s, w):
    a, e = _bz_innen(s, *w)
    return s[a:e].rsplit("/", 1)[-1]


def _bz_optionen(s, name, w, out):
    tab = _BZ_OPTIONEN[name]
    for i in range(1, len(w)):
        a, e = w[i]
        if s[a] != "-":
            continue
        t = s[a:e]
        art = tab.get(t)
        if art is None and name in _BZ_BUENDEL and _BZ_KURZ.fullmatch(t):
            art = tab.get("-" + t[-1])
        if art is not None:
            if i + 1 < len(w):
                _bz_wert(s, w[i + 1][0], w[i + 1][1], art, out)
            continue
        if t.startswith("--"):
            p_ = t.find("=")
            if p_ > 0 and t[:p_] in tab:
                _bz_wert(s, a + p_ + 1, e, tab[t[:p_]], out)
        elif len(t) > 2 and t[:2] in tab and t not in _BZ_KEYTOOL and not t.startswith("/-", 2):    # angehaengt: -PX, nicht "-N/-P"
            _bz_wert(s, a + 2, e, tab[t[:2]], out)


def _bz_stellen(s, name, w, out):
    """Werte an fester Position."""
    t = [s[a:e] for a, e in w]

    def nach(i):                    # Positionsargumente (ohne Optionen) ab Wort i
        return [x for x, v in zip(w[i:], t[i:]) if not v.startswith("-")]

    def nimm(x):
        a, e = _bz_innen(s, *x)
        if _wie_geheim(s[a:e]):
            _bz_wert(s, a, e, "", out)
    ziel = None
    if name in ("rabbitmqctl", "hass"):
        for i, v in enumerate(t):
            if v in (("change_password",) if name == "hass" else ("add_user", "change_password", "authenticate_user")):
                ziel = nach(i + 1)[1:2]
                break
    elif name == "mosquitto_passwd" and any(v.startswith("-") and "b" in v for v in t):
        ziel = nach(1)[2:3]
    elif name == "rclone" and t[1:2] == ["config"] and t[2:3] in (["create"], ["update"]):
        ziel = [w[i + 1] for i in range(3, len(w) - 1)
                if t[i] in ("pass", "password", "password2", "client_secret", "secret_access_key", "token", "key")]
    elif name in ("mc", "mcli"):
        if t[1:3] == ["alias", "set"]:
            ziel = nach(3)[3:4]
        elif t[1:4] == ["config", "host", "add"]:
            ziel = nach(4)[3:4]
    elif name == "vault" and t[1:2] == ["login"]:
        ziel = [x for x in nach(2)[:1] if "=" not in s[x[0]:x[1]] and x[1] - x[0] >= 8]
    elif name in ("npm", "pnpm") and "set" in t[1:3]:
        i = t.index("set", 1)
        if i + 2 < len(w) and t[i + 1].strip("\"'").endswith(("_authToken", "_auth", "_password")):
            ziel = [w[i + 2]]
    elif name == "aws" and t[1:3] == ["configure", "set"] and len(w) > 4 and t[3].endswith(
            ("aws_secret_access_key", "aws_session_token")):
        ziel = [w[4]]
    for x in ziel or ():
        nimm(x)


def _bz_liest(s, w):
    """Liest dieses Kommando ein Passwort von der Standardeingabe? -> Anzahl Heredoc-Zeilen, die es als Passwort nimmt (0 =
    nein). chpasswd: 99 (Zeilen benutzer:passwort)."""
    t = [s[a:e] for a, e in w[:16]]
    if any(v in _BZ_STDIN_OPT for v in t):
        return 1
    i, davor = 0, 0
    while i < len(t):
        n_ = _bz_name(s, w[i])
        if n_ in ("sudo", "doas"):
            i += 1
            while i < len(t) and t[i].startswith("-"):
                o = t[i]
                i += 1
                if o == "--stdin" or (not o.startswith("--") and "S" in o):
                    davor = 1
                if o[-1] in "ugpCDhrtTUR" and not o.startswith("--") or o in ("--user", "--group", "--prompt", "--host"):
                    i += 1
            continue
        if n_ == "ssh":
            i += 1
            while i < len(t) and t[i].startswith("-"):
                i += 2 if t[i] in ("-i", "-p", "-o", "-l", "-L", "-R", "-J", "-F") else 1
            i += 1                                          # Rechnername
            continue
        if n_ in ("nohup", "time", "env", "exec", "then", "do", "{") or "=" in n_:
            i += 1
            continue
        if n_ == "chpasswd":
            return 99
        if n_ in ("passwd", "smbpasswd"):
            return davor + 2
        if n_ in _BZ_STDIN or (i + 1 < len(t) and (n_, t[i + 1]) in _BZ_STDIN2):
            return davor + 1
        return davor
    return davor


def _bz_weiter(s, j):
    """Naechstes Kommando hinter dem Trenner bei j (Zeilenumbruch hinter | ist erlaubt)."""
    while True:
        m = _BZ_LEER.match(s, j) or _BZ_ENDE.match(s, j)
        if not m:
            return _bz_kommando(s, j)
        j = m.end()


def _bz_an_leser(s, a, w, ende, tr):
    """Geht die Ausgabe von echo/printf/yes (Kommando w ab a) an ein Kommando, das ein Passwort liest? Auch als Gruppe
    (echo x; echo x) | passwd und als <(echo x) hinter einer Passwort-Option."""
    if s.startswith("<(", max(0, a - 2)):
        return bool(_BZ_PROZESS.search(s, max(0, a - 80), a))
    if tr in (";", "&&", ")"):                              # Gruppe: nur mit offener Klammer davor in derselben Zeile
        davor = s[max(0, a - 80):a].rsplit("\n", 1)[-1]
        if davor.count("(") <= davor.count(")") and davor.count("{") <= davor.count("}"):
            return False
        for _ in range(4):
            if tr not in (";", "&&", ")"):
                break
            if tr == ")":
                j = ende + 1
                w, ende, tr = _bz_kommando(s, j)
                break
            w, ende, tr = _bz_weiter(s, ende + len(tr))
    for _ in range(3):
        if tr != "|":
            return False
        w, ende, tr = _bz_weiter(s, ende + 1)
        if _bz_liest(s, w):
            return True
    return False


def _bz_heredoc(s, a, w, ende, tr, name, out):
    """<<EOF an ein Kommando, das ein Passwort liest (auch cat <<EOF | sudo -S): die ersten Zeilen sind das Passwort."""
    m = _BZ_LEER.match(s, ende + len(tr))
    j = m.end() if m else ende + len(tr)
    e = _bz_wort(s, j, min(len(s), j + 80))
    wa, we = _bz_innen(s, j, e)
    wort = s[wa:we].lstrip("\\")
    if not wort:
        return
    if name == "cat":
        _, ende2, tr2 = _bz_kommando(s, e)
        if tr2 != "|":
            return
        w, ende2, tr2 = _bz_weiter(s, ende2 + 1)
        zeilen = _bz_liest(s, w)
    else:
        zeilen = _bz_liest(s, w)
        if s[max(0, a - 8):a].rstrip(" \t").endswith("|"):          # x | sudo -S tee f <<EOF: der Heredoc ist Inhalt
            return
        ende2 = e
    if not zeilen:
        return
    nl = None
    grenze = min(len(s), ende2 + _BZ_MAX)
    while ende2 < grenze:                                           # Rest der Befehlszeile bis zum Zeilenende
        nl = _BZ_ENDE.match(s, ende2)
        if nl:
            break
        ende2 += 1
    if not nl:
        return
    trenn, pos = nl.group(0), nl.end()
    for _ in range(min(zeilen, 50)):
        p_ = s.find(trenn, pos, pos + _BZ_MAX)
        e_ = p_ if p_ >= 0 else min(len(s), pos + _BZ_MAX)
        z = s[pos:e_].rstrip("\r")
        if z.strip() == wort or z.startswith(wort + "\""):
            return
        x, y = pos + len(z) - len(z.lstrip()), pos + len(z.rstrip())
        if zeilen == 99:
            p2 = s.find(":", x, y)
            x = p2 + 1 if p2 >= 0 else y
        if _bz_ok(s[x:y]):
            out.append((x, y))
        if p_ < 0:
            return
        pos = p_ + len(trenn)


def _bz_eingabe(s, a, name, w, ende, tr, out):
    """Passwort ueber die Standardeingabe: echo/printf/yes | Leser, Leser <<< wert, Heredoc."""
    if not s.startswith("<(", max(0, a - 2)) and not _BZ_LESER.search(s, a, a + 2 * _BZ_MAX):
        return
    if name in ("echo", "printf", "yes"):
        if (tr in ("|", ";", "&&", ")")) and _bz_an_leser(s, a, w, ende, tr):
            erst, vorher = True, len(out)
            for x, y in w[1:]:
                x, y = _bz_innen(s, x, y)
                v = s[x:y]
                if v.startswith("-"):
                    continue
                if name == "printf" and erst and "%" in v:
                    erst = False
                    continue
                erst = False
                while y - x > 2 and s[x:y].endswith(("\\n", "\\r")):
                    y -= 2
                    while y > x and s[y - 1] == "\\":
                        y -= 1
                p_ = s.find(":", x, y)
                if p_ >= 0 and tr == "|" and "chpasswd" in s[ende:ende + 40]:
                    x = p_ + 1
                if _bz_ok(s[x:y]) and s[x:y] not in ("yes", "no"):
                    out.append((x, y))
            if len(out) - vorher > 1:
                out[vorher:] = [(out[vorher][0], out[-1][1])]
        return
    if tr == "<<<":
        zeilen = _bz_liest(s, w)
        if zeilen:
            m = _BZ_LEER.match(s, ende + 3)
            j = m.end() if m else ende + 3
            x, y = _bz_innen(s, j, _bz_wort(s, j, min(len(s), j + _BZ_MAX)))
            if zeilen == 99:
                p_ = s.find(":", x, y)
                x = p_ + 1 if p_ >= 0 else y
            if _bz_ok(s[x:y]):
                out.append((x, y))
    elif tr in ("<<", "<<-"):
        _bz_heredoc(s, a, w, ende, tr, name, out)


# --- Spaete Regeln (3992/3419): laufen mit den Befehlszeilen NACH allen Mustern und ersetzen nur zusaetzlich. Vor den
# Mustern stuende eine Marke am Wertanfang, und die Muster liessen den Rest stehen
# Cookie-Wert in Anfuehrungszeichen (sid="x", auch maskiert) und hinter einer Shell-Zeilenfortsetzung; den Kopf davor hat
# die Cookie-Regel meist schon ersetzt. Werte nach RFC 6265 ohne Leerraum, Komma, Semikolon, Anfuehrungszeichen, Backslash
_COOKIE_Q = _re.compile(r"\bcookie[ \t]*:[ \t]*(?:\[GEHEIM:header\]|[A-Za-z0-9_.-]{1,64}=)\\{0,8}(?P<q>[\"'])"
                        r"(?P<v>[^\"'\\\s,;]{1,400})(?=\\{0,8}(?P=q))", _I)
# Fortsetzung: gesucht im urspruenglichen Text (die Cookie-Regel nimmt den Backslash mit, danach waere sie nicht erkennbar)
_COOKIE_F = _re.compile(r"\bcookie[ \t]*:[ \t]*[^\n\"' \t][^\n\"']{0,300}?;[ \t]*\\\r?\n[ \t]*"
                        r"(?P<nv>[A-Za-z0-9_.-]{1,64}=(?P<v>[^\"'\\\s;,]{1,400}))(?=[\"'\\\s;,]|$)", _I)
# Passwort-Wort direkt hinter Buchstaben (qm set --cipassword X), nicht --nopassword, --askpassword ...
_LANGOPT = _re.compile(r"(?<![\w-])--(?!(?:no|ask|skip|show|prompt|reset|change|forgot|has|use|with|allow|require|generate|gen|"
                       r"store|without|remove|delete|disable|enable))[a-z]{1,20}(?:password|passwd|passphrase)"
                       r"(?:=|[ \t]+(?!-))(?P<v>" + _ARG_EQ + r")", _I)
# "Passwort:" mit dem Wert in der naechsten Zeile bei CRLF
_ZEILE_CRLF = _re.compile(r"\b(?:passwort|kennwort|password|passphrase|pw|pass)[ \t]*:[ \t]*\r\n[ \t]*(?P<v>[^\s]{4,200})"
                          r"(?=[ \t]*\r?$)", _I | _re.M)


_NACH_LOGIN = _re.compile(r"(?i:zugangsdaten|zugang|login)[ \t]*:?[ \t]+$")
_GEKLEBT = _re.compile(r"[|;&<>()]|\\+[nrt]")


def _spaete_spannen(s, roh):
    """Stellen der spaeten Regeln ausser den Befehlszeilen."""
    out = []
    low = s.lower()
    for rx, tor in ((_COOKIE_Q, "cookie"), (_LANGOPT, "pass"), (_ZEILE_CRLF, "\r\n")):
        if tor in low:
            for m in rx.finditer(s):
                a, e = _bz_innen(s, *m.span("v"))
                if not s.startswith("[GEHEIM:", a) and _bz_ok(s[a:e]):
                    out.append((a, e))
    if "cookie" in low and "\\" in roh:
        fortsetzungen = {(m.group("nv"), len(m.group("v"))) for m in _COOKIE_F.finditer(roh) if _bz_ok(m.group("v"))}
        for nv, laenge in sorted(fortsetzungen)[:50]:               # begrenzt: Laufzeit
            p_ = s.find(nv)
            while p_ >= 0:
                if not _re.match(r"[\w.-]", s[p_ - 1:p_]) and s[p_ + len(nv):p_ + len(nv) + 1] in ("", " ", "\t", "\r", "\n", ";", ",", '"', "'", "\\"):
                    out.append((p_ + len(nv) - laenge, p_ + len(nv)))     # nur als ganzes name=wert, nicht in xlang=deutsch
                p_ = s.find(nv, p_ + len(nv))
    if any(w in low for w in ("totp", "otp", "2fa", "mfa")):
        for m in TOTP.finditer(s):
            v = m.group("v")
            g = _re.split(r"[ -]+|\\+t", v)
            if m.group("m") and m.group("m").rstrip().endswith(('"', "'")) and (
                    len(g) < 2 or not _BZ_Q.match(s, m.end("v"))):      # [GEHEIM:wert]"GRUPPEN" nur als ganzer Rest
                continue
            if any(c.isdigit() for c in v) or len("".join(g)) >= 16 or (len(g) > 1 and all(len(x) == 4 for x in g)):
                x = m.start("m") if m.group("m") and not m.group("m").rstrip().endswith(('"', "'")) else m.start("v")
                out.append((x, m.end("v")))              # "[GEHEIM:wert] REST" wird eine Marke
    return out


def _bz_spannen(s, roh):
    """Alle geheimen Stellen aus Befehlszeilen und spaeten Regeln in s: [(anfang, ende)], sortiert und ohne Ueberschneidung."""
    out = _spaete_spannen(s, roh)
    w, anfaenge, ende, tr = [], [], -1, ""
    rest = 2 * len(s) + 4 * _BZ_MAX              # hoechstens so viel wird innerhalb schon zerlegter Woerter neu zerlegt
    eingabe = "|" in s or "<<" in s or "<(" in s
    for m in _BZ_WERKZEUG.finditer(s):
        a, name = m.start(1), m.group(1)
        opt = name in _BZ_OPTIONEN
        pos = name in ("rabbitmqctl", "hass", "mosquitto_passwd", "rclone", "mc", "mcli", "vault", "npm", "pnpm", "aws")
        if not (opt or pos or eingabe):
            continue
        # dasselbe Kommando nicht zweimal zerlegen (Laufzeit linear)
        i = _bisect(anfaenge, a) - 1
        drin = a < ende and i >= 0 and a < w[i][1]               # steht in einem schon zerlegten Wort
        if drin and (w[i][0] == a or s[a - 1] == "/" or (s[a - 1] == "`" and w[i][0] == a - 1)) and (len(w) < _BZ_WOERTER or i < _BZ_WOERTER // 2):
            teil, t_ende, t_tr = w[i:], ende, tr
        elif drin and _BZ_Q.match(s, w[i][0]):                   # Befehl in Anfuehrungszeichen: hoechstens bis Wortende
            teil, t_ende, t_tr = _bz_kommando(s, a, w[i][1])
        elif drin and s[a - 1] not in "`={/":
            continue
        elif drin and rest <= 0:
            continue
        else:
            w, ende, tr = _bz_kommando(s, a)
            if drin:
                rest -= ende - a + 1
            anfaenge = [x for x, _ in w]
            teil, t_ende, t_tr = w, ende, tr
        if not teil:
            continue
        if opt:
            _bz_optionen(s, name, teil, out)
        elif pos:
            _bz_stellen(s, name, teil, out)
        if eingabe:
            _bz_eingabe(s, a, name, teil, t_ende, t_tr, out)
    fertig = []
    for a, e in sorted(out):
        k = s.rfind("[GEHEIM:", max(0, a - 24), a)
        if k >= 0 and s.find("]", k, a) < 0:                    # Stelle mitten in einer Marke (Trenner ":")
            continue
        k = s.rfind("[GEHEIM:", max(0, e - 24), e)
        if k >= a and s.find("]", k, e) < 0:
            z = s.find("]", e, e + 24)
            e = z + 1 if z >= 0 else e
        if not fertig or a >= fertig[-1][1]:
            fertig.append((a, e))
        elif e > fertig[-1][1]:
            fertig[-1] = (fertig[-1][0], e)
    return fertig


_YAML_SCHLUESSEL = _re.compile(r"[A-Za-z0-9_.-]{1,80}:(?:[ \t\r]|$)")


def _yaml_bloecke(s, ziffer=False):
    """password: | bzw. > samt eingerueckten Folgezeilen. Zum Block gehoert, was tiefer als die Kopfzeile steht (auch
    entgegen der Einzugsziffer) - ausser dem Geschwister-Schluessel eines Listeneintrags ("  name: x" unter "- key: |").
    Leerzeilen gehoeren dazu, wenn danach wieder so tief wie der Inhalt eingerueckt ist. -> (Text, Anzahl)."""
    out, fertig, n = [], 0, 0
    for m in (YAML_KOPF_MARKE if ziffer else YAML_KOPF).finditer(s):
        if m.start() < fertig:
            continue
        boden = len(m.group("ind"))
        spalte = boden + len(m.group("li") or "")
        pos, bis, tief, leer = m.end(), None, None, False
        while pos < len(s):
            e = s.find("\n", pos)
            e = len(s) if e < 0 else e
            z = s[pos:e]
            if z.strip():
                einzug = len(z) - len(z.lstrip(" \t"))
                if einzug <= boden or (leer and einzug < tief):
                    break
                if m.group("li") and einzug == spalte and _YAML_SCHLUESSEL.match(z, einzug):
                    break
                tief = einzug if tief is None else tief
                bis = pos + len(z.rstrip("\r"))
            elif bis is not None:
                leer = True
            pos = e + 1
        if bis is None:
            continue
        v = s[m.end():bis].strip()
        if not (_nur_marken(v) or _ist_platzhalter(v) or v.casefold() in _KEIN_WERT):
            out += [s[fertig:m.end()], " " * tief + _marke("wert")]
            n += 1
            fertig = bis
    return "".join(out) + s[fertig:], n


def schwaerzen(text, bekannte=()):
    """text -> (geschwaerzter Text, Anzahl Schwaerzungen). bekannte = Werte, die der Server kennt (nur Server). Mit
    Vollbreite-Zeichen (ｐａｓｓｗｏｒｄ=...) wird die ASCII-Form geprueft (findet alles, was die Originalform findet, ein
    Durchlauf); ersetzt werden nur die Fundstellen, der uebrige Text bleibt in seiner Form (_zurueck)."""
    if not text:
        return text or "", 0
    if _VOLL_RX.search(text):
        text = _UNSICHTBAR_V.sub("", text)
        a = text.translate(_VOLL)
        erg, k = _schwaerzen(a, [x.translate(_VOLL) for x in bekannte if isinstance(x, str)])
        if erg == a:
            return text, k
        z = _zurueck(text, a, erg)
        return (erg if z is None else z), k
    return _schwaerzen(text, bekannte)


def _schwaerzen(text, bekannte):
    n = [0]

    def ers(art):
        def f(m):
            n[0] += 1
            return _marke(art)
        return f

    def ers2(art, vor=None):
        st = [0]

        def f(m):
            if vor is not None and not _vor_wort(m.string, m, vor, st):
                return m.group(0)
            g = "v" if "v" in m.re.groupindex else 2
            v = m.group(g)
            if _markenrest(m, g):
                return m.group(0)
            vv = v.strip("\"'")
            if _VERWEIS.match(vv):          # openssl -pass env:VAR / file:pfad / fd:3 / stdin: kein Wert
                return m.group(0)
            vv = vv[5:] if vv.startswith("pass:") else vv
            if _ist_platzhalter(vv) or vv.casefold().rstrip(".!?:") in _KEIN_WERT:
                return m.group(0)
            vorn, rest = _marken_vorn(vv)
            if not rest:
                return m.group(0)
            n[0] += 1
            s_ = m.string
            # Anfuehrungszeichen bleiben stehen (--password "[GEHEIM:wert]"): sonst klebt die Marke am folgenden Text und
            # ein zweiter Lauf faende dort einen neuen Wert
            q = v[0] if v[:1] in ("\"", "'") else ""
            qe = q if q and len(v) > 1 and v.endswith(q) else ""
            return s_[m.start():m.start(g)] + q + vorn + _marke(art) + qe + s_[m.end(g):m.end()]
        return f

    text = _UNSICHTBAR.sub("", text)        # Zeichen ohne Breite (zerreissen sonst Tokens) - unsichtbar, also kein Verlust
    text = _DATEN.sub("[Daten]", text)
    roh = text
    # 1. bekannte Werte (laengste zuerst, damit ein Teilwert keinen laengeren zerreisst)
    for v in sorted({x for b in bekannte if isinstance(b, str) and len(b) >= BEKANNT_MIN for x in _varianten(b)}, key=len,
                    reverse=True):
        k = text.count(v)
        if k:
            n[0] += k
            text = text.replace(v, _marke("bekannt"))
    # 2. Bloecke, 3. Tokens mit Praefix
    low = text.lower()

    def tor(worte):
        return worte is None or any(w in low for w in worte)
    for (art, rx), w in zip(BLOECKE, _TORE_BLOECKE):
        if tor(w):
            text = rx.sub(ers(art), text)
    for art, rx in TOKENS:
        if tor(_TORE_TOKENS.get(art)):
            text = rx.sub(ers(art), text)
    # 4. Kopfzeilen, Adressen, Befehlszeilen, natuerliche Sprache
    for (art, rx, *vor), w in zip(KOEPFE, _TORE_KOEPFE):
        if tor(w):
            text = rx.sub(ers2(art, *vor), text)

    def url_tok(m):
        v = m.group(2)
        if not (_zufaellig(v, 16) or _SCHNITT_TOKEN.match(v)) or v.startswith("[GEHEIM:"):
            return m.group(0)
        n[0] += 1
        return m.group(1) + _marke("url")
    if "://" in low:
        text = URL_TOKEN.sub(url_tok, text)

    def satz(m):              # "Passwort ist ..." - nicht bei "ist falsch", "is the same" usw. (erstes Wort nach Artikel)
        vorn, v = _marken_vorn(m.group("v"))         # schon geschwaerzte Marken vorn bleiben, der Rest zaehlt
        w_ = [x.casefold().strip(".,;:!?") for x in v.split()[:2]]
        if not w_ or _ist_platzhalter(v) or v.split()[0] in _YAML_ZEICHEN or (w_[0] in _KEIN_WERT - _ARTIKEL or (
                w_[0] in _ARTIKEL and (len(w_) < 2 or w_[1] in _KEIN_WERT))):
            return m.group(0)
        # mit Woertern dazwischen oder "Schluessel": nur, wenn der Wert nach Geheimnis aussieht ("the password reset flow
        # is broken" bleibt)
        if (m.group("gap") or m.group("kw")[0] in "sS") and not _wie_geheim(v):
            return m.group(0)
        n[0] += 1
        return m.group("k") + vorn + _marke("wert")
    if tor(("passwort", "kennwort", "password", "passphrase", "pw", "schl")):
        text = SATZ.sub(satz, text)

    def wert(pruef, platz=True, kein=True):
        def f(m):
            v = m.group(2)
            if (_markenrest(m, 2) or _nur_marken(v) or (platz and _ist_platzhalter(v)) or (kein and v.casefold().rstrip(".!?") in _KEIN_WERT)
                    or not pruef(v)):
                return m.group(0)
            n[0] += 1
            return m.group(1) + _marke("wert") + (m.group(3) if m.re.groups >= 3 else "")
        return f
    if "pin" in low:
        text = PIN.sub(wert(lambda v: True, False), text)     # nur Ziffern (sonst als Platzhalter gezaehlt)
    if tor(("zugang", "login")):
        # Benutzer / Wert ist Struktur genug: jeder Wert ab 4 Zeichen (auch "geheim"; "Login: 10:30" bleibt)
        text = ZUGANG.sub(wert(lambda v: len(v.rstrip(".,;!?")) >= 4, kein=False), text)
    if tor((" als ", " as ")) and tor(("passwort", "kennwort", "password", "passphrase", "pw")):
        text = ALS.sub(wert(lambda v: v.casefold() not in _ALS_NICHT), text)

    # 5. Mehrzeilige Werte, dann Zuweisungen mit verdaechtigem Namen (KEY=wert, "key": "wert", export KEY=...) - Zaehler
    # wie "tokens: 12" bleiben
    def block(einzug=False):
        def f(m):
            v = m.group(m.re.groups)
            if _nur_marken(v) or _ist_platzhalter(v.strip()) or v.strip().casefold() in _KEIN_WERT:
                return m.group(0)
            n[0] += 1
            return (m.group(1) + (m.group("ind") + "  " if einzug else "") + _marke("wert")
                    + ("\n" if m.group(0).endswith("\n") else ""))
        return f
    if tor(("|", ">")):
        text = YAML_BLOCK.sub(block(True), text)
    if tor(('"""', "'''")):
        text = TOML_BLOCK.sub(block(), text)
    if tor(("pass", "pw", "kennwort")):
        text = NAECHSTE_ZEILE.sub(block(), text)

    def zuw(m):
        name = m.group(1)
        v = m.group(m.re.groups)
        if _ist_platzhalter(v) or v.startswith("[GEHEIM:") or (_ZAEHLER.search(name.rstrip("\"': =\t")) and v.isdigit()):
            return m.group(0)
        n[0] += 1
        return m.group(1) + _marke("wert")

    def zuw_haupt(m):
        k = m.group("k")
        for g, vor in (("dq", '"'), ("sq", "'"), ("app", ""), ("v", None)):
            v = m.group(g)
            if v is not None:
                break
        vor = m.group("o") if vor is None else vor
        if v in _YAML_ZEICHEN or _go_test(m, "nm", v) or _ist_platzhalter(v) or v.startswith("[GEHEIM:") or (_ZAEHLER.search(k.rstrip("\"': =\t")) and v.isdigit()) \
                or (v.casefold() in _AUTH_SCHEMA and "authoriz" in k.casefold()):     # 3986: "Authorization: Bearer <...>"
            return m.group(0)
        n[0] += 1
        return k + vor + _marke("wert")

    def zuw_familie(m):       # Passwort-Familie: Wert bis zum Zeilenende (Go-Testausgabe "--- PASS: TestX" bleibt)
        v = m.group("v") if m.group("v") is not None else m.group("of")
        if (_nur_marken(v) or _ist_platzhalter(v) or v.strip().casefold().rstrip(".!?") in _KEIN_WERT
                or _go_test(m, "fn", v)):
            return m.group(0)
        n[0] += 1
        return m.group("k") + (m.group("oq") or "") + _marke("wert")
    for (art, rx), w in zip(ZUWEISUNGEN, _TORE_ZUW):
        if not tor(w):
            continue
        if art == "haupt":           # teuer: nur auf Zeilen mit Trenner und Namensteil (Laufzeit bei langen Texten)
            teile, cur, cur_ok = [], [], False
            for z in text.splitlines(True):          # benachbarte passende Zeilen zusammen (wenige sub-Aufrufe)
                z_ok = bool(_VORAB.search(z) and _TRENNER.search(z))
                if cur and z_ok != cur_ok:
                    teile.append((cur_ok, "".join(cur)))
                    cur = []
                cur.append(z)
                cur_ok = z_ok
            if cur:
                teile.append((cur_ok, "".join(cur)))
            text = "".join(rx.sub(zuw_haupt, FAMILIE.sub(zuw_familie, t_)) if ok_ else t_ for ok_, t_ in teile)
        else:
            text = rx.sub(zuw, text)

    def tab(m):
        v = m.group(m.re.groups)
        if (_ist_platzhalter(v) or v.startswith("[GEHEIM:") or _klassen(v) < 2
                or not any(c.isdigit() or not c.isalnum() for c in v)):
            return m.group(0)
        n[0] += 1
        return m.group(1) + _marke("wert")
    if "|" in low:
        text = TABELLE.sub(tab, text)

    # 6. .env-Bloecke: ab 3 Zeilen KEY=wert hintereinander jeden zufaellig aussehenden Wert
    zeilen = list(_ENV_ZEILE.finditer(text))
    if len(zeilen) >= 3:
        folge, teile = [], []
        for m in zeilen:
            if folge and text.count("\n", folge[-1].end(), m.start()) > 1:
                teile.append(folge)
                folge = []
            folge.append(m)
        teile.append(folge)
        weg = [m for f in teile if len(f) >= 3 for m in f if not m.group(2).startswith("[GEHEIM:") and _zufaellig(m.group(2), 12)]
        for m in reversed(weg):
            n[0] += 1
            text = text[:m.start(2)] + _marke("env") + text[m.end(2):]

    # 7. Rest: lange Zufallsfolgen (Base64/URL-sicher) und lange Hex-Werte ohne Hash-Kontext
    def rest(m):
        v = m.group(0)
        vor = text_[max(0, m.start() - 16):m.start()]
        hex_ = _HEX.match(v) or _HEX_UUID.match(v)
        if hex_:
            a_ = max(text_.rfind("\n", max(0, m.start() - 80), m.start()) + 1, m.start() - 80)     # Umgebung in der Zeile
            e_ = text_.find("\n", m.end(), m.end() + 80)
            zeile = text_[a_:m.start()] + " " + text_[m.end():e_ if e_ >= 0 else m.end() + 80]
            if _HEX_KW.search(zeile) and not _HEX_HASHWORT.search(zeile):
                pass                                  # Token/Schluessel neben dem Wort -> weg
            elif (len(v) < 48 or not _HEX.match(v) or _HASH_VOR.search(vor) or _HEX_HASHWORT.search(zeile)
                  or text_.startswith("  ", m.end())):     # Hash-Kontext, sha256sum-Ausgabe "<hex>  datei"
                return v
        elif v.startswith(("/", "sha1-", "sha256-", "sha384-", "sha512-")) or "//" in v or _klassen(v) < 3 or entropie(v) < 4.0:
            return v
        n[0] += 1
        return _marke("entropie")
    text_ = text
    text = _KANDIDAT.sub(rest, text)

    # 8. Zusaetze (3419/3992): YAML-Bloecke, Zerleger und Tabelle, spaete Regeln. ALLES Neue laeuft hier, nach der
    # unveraenderten Kette davor, und ersetzt nur zusaetzlich
    if "|" in roh or ">" in roh:
        text, k = _yaml_bloecke(text, bool(_YAML_ZIFFER.search(roh)))
        n[0] += k
    spannen = _bz_spannen(text, roh)
    if spannen:
        teile, pos = [], 0
        for a_, e_ in spannen:
            teile += [text[pos:a_], _marke("wert")]
            pos = e_
            # "login [GEHEIM:wert]|cat": ein zweiter Lauf hielte "|cat" fuer den Wert hinter "[GEHEIM:" - Abstand lassen
            if _NACH_LOGIN.search(text, max(0, a_ - 24), a_) and _GEKLEBT.match(text, e_):
                teile.append(" ")
        n[0] += len(spannen)
        text = "".join(teile) + text[pos:]
    return text, n[0]
# --- GEHEIM-ENDE ---


def log(event, what):
    """Eine Zeile ohne Inhalte (nie Token, Eingabe oder Erinnerungen)."""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        if os.path.exists(LOG) and os.path.getsize(LOG) > LOG_MAX:
            os.replace(LOG, LOG + ".1")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {event or '-'} {what} ({(time.monotonic() - _T0) * 1000:.0f} ms)\n")
    except OSError:
        pass


def strip_envelopes(text):
    """Bekannte Huellen entfernen; was uebrig bleibt, ist die Eingabe der Person (ohne Huelle: Text unveraendert)."""
    out = _ENV_NOTE.sub("", _ENV_LINE.sub("", _ENV_BLOCK.sub("", text)))
    return out.strip() if out != text else text


def load_config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log(None, "Einstellung unlesbar")
        return {}


def _file_token(path):
    path = os.path.expanduser(path)
    st = os.stat(path)
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise PermissionError("Token-Datei nicht chmod 600")
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def token(cfg, budget):
    if os.environ.get("SAGA_TOKEN_FILE"):
        return _file_token(os.environ["SAGA_TOKEN_FILE"])
    kc = cfg.get("keychain")
    if isinstance(kc, dict) and sys.platform == "darwin":
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", str(kc.get("service") or "saga-hooks"),
                            "-a", str(kc.get("account") or "default"), "-w"], capture_output=True, text=True,
                           timeout=max(0.1, min(0.8, budget)))
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    if cfg.get("token_file"):
        return _file_token(cfg["token_file"])
    raise LookupError("kein Token")


def project(cfg, cwd):
    p = os.environ.get("SAGA_PROJEKT")
    if p and p.strip():
        return p.strip()
    m = cfg.get("projects")
    if not isinstance(m, dict) or not cwd:
        return None
    cwd = os.path.realpath(os.path.expanduser(cwd))
    best, name = -1, None
    for k, v in m.items():
        if not isinstance(v, str) or not isinstance(k, str):
            continue
        root = os.path.realpath(os.path.expanduser(k))
        if (cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep)) and len(root) > best:
            best, name = len(root), v.strip() or None
    return name


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keine Weiterleitungen: urllib gaebe den Authorization-Header sonst an jedes Ziel weiter (auch an einen anderen Host,
    z. B. die Anmeldeseite eines vorgeschalteten Proxys, oder unverschluesselt per http). 3xx -> HTTPError -> still exit 0."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def plain_remote(url):
    """http:// zu etwas anderem als diesem Rechner (localhost, 127.0.0.0/8, ::1)?"""
    from urllib.parse import urlparse
    try:
        pu = urlparse(url)
        host = (pu.hostname or "").lower()
    except ValueError:
        return False
    return pu.scheme == "http" and not (host in ("localhost", "::1") or host.startswith("127."))


def call(url, tok, method, path, body, budget):
    data = json.dumps(body).encode() if body is not None else None
    rq = urllib.request.Request(url.rstrip("/") + path, data=data, method=method, headers={
        "Authorization": "Bearer " + tok, "Accept": "application/json", "Content-Type": "application/json",
        "User-Agent": "saga-hooks/" + VERSION})
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(rq, timeout=max(0.05, budget)) as r:
        return json.loads(r.read(4 * 1024 * 1024) or b"{}")


def run(inp):
    cfg = load_config()
    limit = float(cfg.get("timeout") or 1.5)
    ev = inp.get("hook_event_name") or inp.get("hookEventName")
    if ev not in EVENTS:
        return None, ev, "anderes Ereignis"
    url = os.environ.get("SAGA_URL") or cfg.get("url")
    if not url:
        return None, ev, "keine Adresse"
    if plain_remote(url):
        log(ev, "Warnung: http ohne TLS zu einem anderen Rechner - Token und Eingaben gehen im Klartext (https nehmen)")
    budget = lambda: limit - (time.monotonic() - _T0) - 0.05          # noqa: E731
    if ev == "UserPromptSubmit":
        prompt = inp.get("prompt")
        if not isinstance(prompt, str) or prompt.lstrip().startswith("/"):
            return None, ev, "uebersprungen"
        raw, prompt = prompt, strip_envelopes(prompt[:SCAN_MAX])
        if len(prompt.strip()) < int(cfg.get("min_chars") or 12):
            return None, ev, "nur Systemtext" if prompt != raw[:SCAN_MAX] else "uebersprungen"
        prompt = schwaerzen(prompt)[0]               # 3986: nie ungeschwaerzt an den Server
    tok = token(cfg, budget())
    if ev == "SessionStart":
        d = call(url, tok, "GET", "/api/v1/memory/core", None, budget())
    else:
        b = {"text": prompt.strip()[:TEXT_MAX], "limit": max(1, min(5, int(cfg.get("limit") or 5))), "einblendung": True}
        pj = project(cfg, inp.get("cwd") or os.getcwd())
        if pj:
            b["projekt"] = pj
        d = call(url, tok, "POST", "/api/v1/memory/recall", b, budget())
    ctx = d.get("kontext") if isinstance(d, dict) else None
    if not isinstance(ctx, str) or not ctx.strip():
        return None, ev, "keine Treffer"
    n = len(d.get("treffer") or ()) if ev == "UserPromptSubmit" else 1
    return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": ctx}}, ev, f"ok {n}"


def _watchdog(limit):
    """Harte Grenze (haengendes DNS, langsamer Schluesselbund): still beenden, nichts ausgeben."""
    time.sleep(limit)
    if _DONE.is_set():
        return
    log(None, "Zeitlimit")
    os._exit(0)


def main():
    ev = None
    try:
        lim = float(load_config().get("timeout") or 1.5)
        threading.Thread(target=_watchdog, args=(max(0.2, min(10.0, lim)),), daemon=True).start()
        raw = sys.stdin.read(1024 * 1024)
        inp = json.loads(raw) if raw.strip() else {}
        if not isinstance(inp, dict):
            inp = {}
        ev = inp.get("hook_event_name")
        out, ev, what = run(inp)
        _DONE.set()
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False))
            sys.stdout.flush()
        log(ev, what)
    except urllib.error.HTTPError as ex:
        log(ev, f"HTTP {ex.code}")
    except Exception as ex:  # noqa: BLE001 - nie blockieren: jeder Fehler -> still exit 0
        log(ev, type(ex).__name__)
    os._exit(0)


if __name__ == "__main__":
    main()
