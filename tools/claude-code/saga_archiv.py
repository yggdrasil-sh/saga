#!/usr/bin/env python3
"""Saga-Gedaechtnis-Archiv fuer Claude Code (2675, Stufe 1; Vertrag docs/MEMORY.md 15, Anleitung docs/CLAUDE-CODE-HOOKS.md).

Liest Claude-Code-Sitzungsprotokolle (JSONL unter ~/.claude/projects/<ordner>/<sitzung>.jsonl), zerlegt sie in
Austauschpaare (Nutzer-Eingabe + alles bis zur naechsten: Antworttext, Werkzeugaufrufe, Werkzeugausgaben), schwaerzt
Geheimnisse, kuerzt lange Ausgaben auf Kopf und Ende und laedt die Paare nach POST /api/v1/memory/archiv. Verbindlich
filtert und kuerzt der Server noch einmal; dieser Client filtert vorher, damit Geheimnisse gar nicht erst die Leitung sehen.

Nicht im Archiv: Gedankengaenge (thinking), Sub-Agenten-Protokolle (subagents/, isSidechain), Meta- und Systemzeilen,
Anhaenge, Huellen wie <system-reminder>; Ausgaben der Gedaechtnis-Werkzeuge (wake, recall ...) nur als Vermerk.

Aufrufe (nur Standardbibliothek, Python >= 3.9; Zugang wie saga_hooks.py: ~/.config/saga/hooks.json + Schluesselbund
bzw. Token-Datei, Token mit Bereich "memory"; das Archiv muss im Konto eingeschaltet sein):
  saga_archiv.py datei <pfad.jsonl> [--trocken]     eine Sitzung hochladen (nur Neues seit dem letzten Lauf)
  saga_archiv.py alle [--seit JJJJ-MM-TT] [--trocken] alle Sitzungen unter ~/.claude/projects (ohne subagents/)
  saga_archiv.py hook                                 fuer einen SessionEnd-Hook: liest {transcript_path, ...} von stdin,
                                                      arbeitet im Hintergrund weiter, beendet sich sofort (exit 0)
--trocken: nichts senden, nur Zahlen ausgeben (Paare, Bloecke, Zeichen, Schwaerzungen) - nie Inhalte.
Stand je Datei: ~/.cache/saga-archiv-stand.json (Groesse, Zeit, letztes Paar). Log ohne Inhalte: ~/.cache/saga-archiv.log.
Dieses Skript richtet KEINEN Hook ein - siehe docs/CLAUDE-CODE-HOOKS.md."""
import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

VERSION = "1"
CLIENT = "saga-archiv/" + VERSION
KANAL = "claude-code"
PROJEKTE = os.path.expanduser("~/.claude/projects")
STAND = os.path.expanduser("~/.cache/saga-archiv-stand.json")
LOG = os.path.expanduser("~/.cache/saga-archiv.log")
BATCH_BYTES = 1_500_000              # unter REQUEST_MAX (2 MB) des Servers, gemessen wie gesendet (_bytes)
BATCH_PAARE = 200
PAAR_BLOECKE = (200, 199)            # je Paar hoechstens Kopf + Ende + ein Vermerk (BLOECKE_MAX des Servers: 400)
PAAR_BYTES = 1_200_000               # je Paar (unter BATCH_BYTES); laengere Paare verlieren Bloecke in der Mitte
# Vorkuerzung im Client (grosszuegiger als der Server, der verbindlich kuerzt)
VOR = {"nutzer": 8000, "text": 40000, "werkzeug": 3000, "ergebnis": 4000}
# Werkzeuge, deren Ausgabe Gedaechtnis-Inhalte wiederholt (sonst stuenden Ich-Kern und Erinnerungen in jeder Sitzung)
ECHO = ("wake", "recall", "recall_used", "nap", "shadow_report", "recall_eval", "remember")
ECHO_TEXT = "[Gedächtnis-Ausgabe ausgelassen]"

# --- GEHEIM-ANFANG (gleich in tools/claude-code/saga_archiv.py) ---
import base64 as _b64
import math as _math
import re as _re
from urllib.parse import quote as _quote, quote_plus as _quote_plus

GEHEIM_VERSION = 3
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
    ("header", _re.compile(r"((?:set-)?cookie\s*:\s*)([^\n\"']+)", _I)),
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
_ARTIKEL = {"der", "die", "das", "ein", "eine", "the", "a", "an", "mein", "my"}
# Benutzerteil einer Adresse ohne Doppelpunkt (https://TOKEN@host): nur wenn er wie ein Schluessel aussieht
URL_TOKEN = _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://)([^\s:/@\"'<>]{16,200})(?=@)", _I)
# Woerter, die nach "Passwort ist" kein Passwort sind
_KEIN_WERT = {"falsch", "richtig", "korrekt", "abgelaufen", "leer", "ungueltig", "ungültig", "gesetzt", "geaendert", "geändert",
              "nicht", "noch", "zu", "das", "der", "die", "ein", "eine", "jetzt", "dasselbe", "gleich", "wrong", "correct", "expired",
              "empty", "invalid", "set", "not", "too", "still", "the", "a", "an", "now", "same", "required", "pflicht", "optional",
              "neu", "new", "alt", "old", "geheim", "secret", "sicher", "secure", "schwach", "weak", "stark", "strong", "hier",
              "here", "unten", "oben", "below", "above", "bekannt", "known", "unbekannt", "unknown"}
# Name einer Zuweisung, deren Wert geschwaerzt wird (author/authority sind keine Geheimnisse)
_NAME_KW = (r"(?:passw(?:or)?d|passwort|kennwort|passphrase|sshpass|(?<![a-z])pass(?![a-z])|(?<![a-z])pw(?![a-z])|psk|pwd|secret|geheim|"
            r"token|api[_-]?key|apikey|private[_-]?key|credential|auth(?!or)|cookie|session[_-]?(?:id|key|secret)|salt|dsn|"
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
    # Beschriftete Zeilen: TOTP-Schluessel, Wiederherstellungscodes (Rest der Zeile bzw. die folgenden Code-Zeilen)
    ("wert", _re.compile(r"((?:geheime[rs]?[ \t]+schl(?:ü|ue)ssel|setup-?key|secret[ \t]+key|totp[ \t]+secret)[ \t]*:[ \t]*)"
                         r"([A-Za-z0-9][A-Za-z0-9 ]{7,120}[A-Za-z0-9])", _I)),
    ("wert", _re.compile(r"((?:recovery|backup|wiederherstellungs?)[- ]?codes?[ \t]*:?[ \t]*\n)"
                         r"((?:[ \t]*[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12})+[ \t]*(?:\n|$))+)", _I)),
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
                         r"((?:(?P=ind)[ \t]+\S[^\n]*(?:\n|$))+)", _I | _re.M)
TOML_BLOCK = _re.compile(r"(" + NAME + r"[ \t]*=[ \t]*(?P<q>\"\"\"|'''))([^\x00]{1,4000}?)(?=(?P=q))", _I)
NAECHSTE_ZEILE = _re.compile(r"(\b(?:passwort|kennwort|password|passphrase|pw|pass)[ \t]*:[ \t]*\n[ \t]*)([^\s]{4,200})[ \t]*$",
                             _I | _re.M)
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
                ("login",), ("password",), (":",))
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
_ZAEHLER = _re.compile(r"tokens?\W*$|_tokens$|^max_tokens|count|anzahl|_ms$|_len$|[_-](?:ttl|timeout|port|size|length|lifetime|"
                      r"age|days|hours|minutes|seconds|secs?|expir\w*|version|id)\W*$", _I)
_ENV_ZEILE = _re.compile(r"^[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*[\"']?([^\s\"']*)[\"']?[ \t]*$", _re.M)
_KANDIDAT = _re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{32,}(?![A-Za-z0-9+/=_-])")
_HEX = _re.compile(r"^[0-9a-fA-F]+$")
_HASH_VOR = _re.compile(r"(?:sha(?:1|224|256|384|512)|md5|digest|hash|commit|checksum|prüfsumme|pruefsumme|etag|oid)\W{0,3}$", _I)
# Zeichen ohne Breite nur ZWISCHEN ASCII-Zeichen (zerreissen sonst Tokens); Emoji-ZWJ und ZWNJ in Fremdschriften bleiben
_UNSICHTBAR = _re.compile("(?<=[\x21-\x7e])[\u200b\u200c\u200d\u2060\ufeff]{1,8}(?=[\x21-\x7e])")
# Lange Hex-Werte und UUIDs neben einem Schluesselwort (Token, Secret, Key, Passwort) ohne Hash-Kontext
_HEX_UUID = _re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_KW = _re.compile(r"token|secret|key|passw|kennwort|geheim", _I)
_HEX_HASHWORT = _re.compile(r"sha\d|sha-|\bsha\b|md5|blake|digest|commit|integrity|hash|checksum|prüfsumme|pruefsumme|etag|\boid\b|"
                            r"revision|\brev\b|merge|tree|parent", _I)
_DATEN = _re.compile(r"data:[a-z]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", _I)
# Werkzeugaufrufe, deren AUSGABE ganz ersetzt wird (Dateien mit Zugangsdaten, Schluesselbund, Umgebung)
SENSIBLE_DATEI = _re.compile(r"(?:^|[\s/\"'=])(?:\.env(?:\.[\w.-]+)?|[\w.-]*\.(?:pem|key|p12|pfx|jks|keystore|kdbx)|id_(?:rsa|dsa|ecdsa|"
                             r"ed25519)(?!\.pub)|[\w.-]*credentials[\w.-]*|[\w.-]*secrets?(?:\.[\w]+)?|\.netrc|\.pgpass|\.npmrc|"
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


def schwaerzen(text, bekannte=()):
    """text -> (geschwaerzter Text, Anzahl Schwaerzungen). bekannte = Werte, die der Server kennt (nur Server). Mit
    Vollbreite-Zeichen (ｐａｓｓｗｏｒｄ=...) wird die ASCII-Form geprueft (findet alles, was die Originalform findet, ein
    Durchlauf); ersetzt werden nur die Fundstellen, der uebrige Text bleibt in seiner Form (_zurueck)."""
    if not text:
        return text or "", 0
    if _VOLL_RX.search(text):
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
            if (_nur_marken(v) or (platz and _ist_platzhalter(v)) or (kein and v.casefold().rstrip(".!?") in _KEIN_WERT)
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
        if v in _YAML_ZEICHEN or _go_test(m, "nm", v) or _ist_platzhalter(v) or v.startswith("[GEHEIM:") or (_ZAEHLER.search(k.rstrip("\"': =\t")) and v.isdigit()):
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
    return text, n[0]
# --- GEHEIM-ENDE ---


def ist_echo(name):
    """mcp__<server>__recall usw. (Gedaechtnis-Werkzeuge jedes Saga-Servers)."""
    return isinstance(name, str) and name.startswith("mcp__") and name.rsplit("__", 1)[-1] in ECHO


def kopf_ende(s, maxz):
    """Text auf Kopf und Ende kuerzen (an Zeilengrenzen, sonst an Zeichen)."""
    if len(s) <= maxz:
        return s
    k, e = maxz * 3 // 5, maxz * 2 // 5
    a = s[:k]
    if "\n" in a[k // 2:]:
        a = a[:a.rfind("\n")]
    b = s[-e:]
    if "\n" in b[:e // 2]:
        b = b[b.find("\n") + 1:]
    return f"{a}\n[… {len(s) - len(a) - len(b)} Zeichen gekürzt …]\n{b}"


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


ROH_MAX = 200_000                   # laengere Felder vor dem Filtern grob kuerzen (Laufzeit des Filters)


def _k(s, n):
    """Feld fuer werkzeug_text: ERST filtern, dann kuerzen, dann einen offenen Wert an der Schnittkante schwaerzen."""
    s = schwaerzen(str(s or "")[:ROH_MAX])[0]
    if len(s) <= n:
        return s
    a = s[:n]
    i = a.rfind("[GEHEIM:")
    if i >= 0 and "]" not in a[i:]:          # nicht mitten in einer Marke schneiden
        a = a[:i] + _marke("wert")
    return schnitt(a, ende=True)[0] + " […]"


def werkzeug_text(name, inp):
    """Eingabe eines Werkzeugaufrufs als kurzer Text (geschwaerzt; Schreiben in sensible Dateien: nur der Pfad)."""
    if not isinstance(inp, dict):
        return _k(inp, 500)
    g = inp.get
    pfad = str(g("file_path") or g("notebook_path") or "")
    if sensibel_schreiben(name, pfad):
        return _k(pfad, 500) + "\n" + _marke("datei")
    if name == "Bash":
        ziel = schreib_ziel(name, str(g("command") or "")[:ROH_MAX])
        if ziel:                                    # echo ... | tee ~/.netrc, cat > .env: nur das Ziel
            return _k(ziel, 500) + "\n" + _marke("datei")
        return _k(g("command"), 1000)
    if name in ("Read", "NotebookRead"):
        return _k(pfad, 500) + (f" (ab {g('offset')})" if g("offset") else "")
    if name == "Edit":
        return f"{_k(pfad, 500)}\n- {_k(g('old_string'), 600)}\n+ {_k(g('new_string'), 600)}"
    if name == "MultiEdit":
        return f"{_k(pfad, 500)} ({len(g('edits') or [])} Änderungen)"
    if name == "Write":
        return f"{_k(pfad, 500)}\n" + "\n".join(_k(g("content"), 20000).splitlines()[:10])
    if name in ("Grep", "Glob"):
        return _k(f"{g('pattern') or ''} {g('path') or ''}".strip(), 1000)
    if name in ("Agent", "Task"):
        return f"{_k(g('description'), 200)}\n{_k(g('prompt'), 800)}".strip()
    if name == "WebFetch":
        return _k(g("url"), 1000)
    if name == "WebSearch":
        return _k(g("query"), 1000)
    return _k(json.dumps(inp, ensure_ascii=False), 500)


def _ergebnis_text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for b in c:
            if isinstance(b, dict) and b.get("type") == "text":
                out.append(str(b.get("text") or ""))
            elif isinstance(b, dict) and b.get("type") == "image":
                out.append("[Bild]")
        return "\n".join(out)
    return ""


def _strip(text):
    try:
        import saga_hooks
        return saga_hooks.strip_envelopes(text)
    except ImportError:
        return text


def _ref(v):
    """tool_use_id als Bezug zwischen Werkzeugaufruf und Ergebnis (der Server ordnet damit parallele Aufrufe zu)."""
    return v[:100] if isinstance(v, str) and v else None


def zerlegen(zeilen):
    """JSONL-Zeilen einer Sitzung -> (meta, paare). paare = [{"nr", "zeit", "bloecke": [{"art", "name"?, "text"}]}].
    Geschwaerzt (ohne bekannte Werte) und vorgekuerzt; meta = {"sitzung", "cwd", "zweig", "geschwaerzt"}."""
    meta = {"sitzung": None, "cwd": None, "zweig": "", "geschwaerzt": 0, "ausgelassen": 0}
    paare, cur, werkzeuge = [], None, {}

    def neu(zeit):
        nonlocal cur
        cur = {"nr": len(paare), "zeit": zeit, "bloecke": []}
        paare.append(cur)

    def add(art, text, name=None, zeit=None, ref=None):
        if cur is None:
            neu(zeit or 0.0)
        if not text:
            return
        if len(text) > ROH_MAX:                   # grob auf Kopf und Ende (Laufzeit des Filters); die Kante faellt beim
            text = kopf_ende(text, ROH_MAX)         # feinen Kuerzen weg (VOR ist weit kleiner), schnitt prueft sie trotzdem
        t_, n = schwaerzen(text)
        t_, n2 = schnitt(kopf_ende(t_, VOR[art]))
        meta["geschwaerzt"] += n + n2 + (text.count("[GEHEIM:") if art == "werkzeug" else 0)
        b = {"art": art, "text": t_}
        if name:
            b["name"] = name
        if ref:
            b["id" if art == "werkzeug" else "bezug"] = ref
        cur["bloecke"].append(b)

    for raw in zeilen:
        try:
            o = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(o, dict) or o.get("type") not in ("user", "assistant") or o.get("isSidechain") or o.get("isMeta"):
            continue
        meta["sitzung"] = meta["sitzung"] or o.get("sessionId")
        meta["cwd"] = meta["cwd"] or o.get("cwd")
        meta["zweig"] = meta["zweig"] or o.get("gitBranch") or ""
        zeit = _ts(o.get("timestamp"))
        msg = o.get("message") if isinstance(o.get("message"), dict) else {}
        c = msg.get("content")
        if o["type"] == "user":
            teile = [c] if isinstance(c, str) else (c if isinstance(c, list) else [])
            for b in teile:
                if isinstance(b, str) or (isinstance(b, dict) and b.get("type") == "text"):
                    s = b if isinstance(b, str) else str(b.get("text") or "")
                    s = _strip(s).strip()
                    if not s or s.startswith("[Request interrupted"):
                        continue
                    neu(zeit or (cur["zeit"] if cur else 0.0))
                    add("nutzer", s)
                elif isinstance(b, dict) and b.get("type") == "image":
                    add("nutzer", "[Bild]", zeit=zeit)
                elif isinstance(b, dict) and b.get("type") == "tool_result":
                    ref = _ref(b.get("tool_use_id"))
                    name, eing = werkzeuge.get(b.get("tool_use_id"), (None, ""))
                    if ist_echo(name):
                        add("ergebnis", ECHO_TEXT, zeit=zeit, ref=ref)
                    elif sensible_quelle(eing):
                        meta["geschwaerzt"] += 1
                        add("ergebnis", "[GEHEIM:datei]", zeit=zeit, ref=ref)
                    else:
                        s = _ergebnis_text(b.get("content"))
                        add("ergebnis", ("Fehler: " if b.get("is_error") else "") + s if s else "", zeit=zeit, ref=ref)
        else:
            for b in c if isinstance(c, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    add("text", str(b.get("text") or "").strip(), zeit=zeit)
                elif b.get("type") == "tool_use":
                    name = str(b.get("name") or "?")[:100]
                    eing = werkzeug_text(name, b.get("input"))
                    # sensibel? an der UNGEKUERZTEN Eingabe pruefen (der Befehl kann hinter der Kuerzung stehen)
                    roh = b.get("input") if isinstance(b.get("input"), dict) else {}
                    pruef = str(roh.get("command") or roh.get("file_path") or roh.get("notebook_path") or "")[:ROH_MAX] or eing
                    werkzeuge[b.get("id")] = (name, pruef)
                    add("werkzeug", eing or "-", name=name, zeit=zeit, ref=_ref(b.get("id")))
                # thinking/redacted_thinking: nicht im Archiv
    paare = [p for p in paare if p["bloecke"]]
    for p in paare:
        p["zeit"] = p["zeit"] or 0.0
        meta["ausgelassen"] += begrenzen(p)
    return meta, paare


def _bytes(o):
    """JSON wie gesendet: UTF-8 ohne \\u-Escapes (kyrillisch, CJK sonst bis 6 Bytes je Zeichen). Messen (stapel,
    begrenzen) und Senden (_post) nutzen dieselbe Form. Einzelne Ersatzzeichen (kaputte Surrogate) -> '?'."""
    return json.dumps(o, ensure_ascii=False).encode("utf-8", "replace")


def begrenzen(p):
    """Ein Paar auf die Grenzen des Servers bringen (Bloecke je Paar, Bytes je Anfrage): hoechstens PAAR_BLOECKE vom Anfang
    und vom Ende und je die Haelfte von PAAR_BYTES, dazwischen ein Vermerk. -> Anzahl ausgelassener Bloecke."""
    bl = p["bloecke"]
    gr = [len(_bytes(b)) for b in bl]
    if len(bl) <= sum(PAAR_BLOECKE) + 1 and sum(gr) <= PAAR_BYTES:
        return 0
    halb = PAAR_BYTES // 2
    kopf = s = 0
    while kopf < len(bl) and kopf < PAAR_BLOECKE[0] and s + gr[kopf] <= halb:
        s += gr[kopf]
        kopf += 1
    ende = s = 0
    while ende < len(bl) - kopf and ende < PAAR_BLOECKE[1] and s + gr[len(bl) - 1 - ende] <= halb:
        s += gr[len(bl) - 1 - ende]
        ende += 1
    weg = len(bl) - kopf - ende
    p["bloecke"] = bl[:kopf] + [{"art": "text", "text": f"[… {weg} Blöcke ausgelassen …]"}] + bl[len(bl) - ende:]
    return weg


def stapel(paare):
    """Paare in Anfragen unter BATCH_BYTES / BATCH_PAARE teilen."""
    out, cur, size = [], [], 0
    for p in paare:
        n = len(_bytes(p))
        if cur and (size + n > BATCH_BYTES or len(cur) >= BATCH_PAARE):
            out.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += n
    if cur:
        out.append(cur)
    return out


def log(what):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}\n")
    except OSError:
        pass


def _stand_laden():
    try:
        with open(STAND, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _stand_speichern(d):
    os.makedirs(os.path.dirname(STAND), exist_ok=True)
    tmp = STAND + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, STAND)


def _post(url, tok, body, timeout=60):
    import ssl
    import urllib.request
    import saga_hooks
    rq = urllib.request.Request(url.rstrip("/") + "/api/v1/memory/archiv", data=_bytes(body), method="POST",
                                headers={"Authorization": "Bearer " + tok, "Accept": "application/json",
                                         "Content-Type": "application/json", "User-Agent": CLIENT})
    opener = urllib.request.build_opener(saga_hooks._NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(rq, timeout=timeout) as r:
        return json.loads(r.read(1024 * 1024) or b"{}")


def _abgelehnt(ex):
    """Der Server lehnt den Inhalt ab (400 ungueltig, 413 zu gross, 422): ein erneuter Versuch aendert nichts."""
    import urllib.error
    return isinstance(ex, urllib.error.HTTPError) and ex.code in (400, 413, 422)


RATE_WARTEN_MAX = 60                 # Sekunden: hoechstens so lange auf Retry-After warten (Server: 30 Uploads je Minute)
_schlafen = time.sleep               # Tests ersetzen das


def _warten(ex):
    """429: Retry-After (Sekunden) lesen, auf 1..RATE_WARTEN_MAX begrenzt; fehlt die Angabe, RATE_WARTEN_MAX."""
    try:
        w = float((getattr(ex, "headers", None) or {}).get("Retry-After") or RATE_WARTEN_MAX)
    except (TypeError, ValueError):
        w = RATE_WARTEN_MAX
    return min(RATE_WARTEN_MAX, max(1.0, w))


def _einmal(sender, body):
    """Eine Anfrage; bei 429 einmal warten (Retry-After) und wiederholen. Ein zweites 429 geht nach oben (Stand bleibt)."""
    import urllib.error
    try:
        return sender(body)
    except urllib.error.HTTPError as ex:
        if ex.code != 429:
            raise
        _schlafen(_warten(ex))
        return sender(body)


def _senden(sender, body0, teil, weg):
    """Eine Anfrage senden -> Liste der Antworten. Lehnt der Server sie ab (400/413/422), den Stapel halbieren und beide
    Haelften senden (rekursiv: bei einem abgelehnten Paar unter 200 etwa 2*log2(n) Anfragen statt n - das Ratenlimit von 30
    je Minute haelt); ein einzeln abgelehntes Paar wird uebersprungen (Nr. in weg), statt die ganze Datei bei jedem Lauf
    scheitern zu lassen. Andere Fehler (Netz, 5xx, Anmeldung, zweites 429) gehen nach oben: der Stand bleibt, der naechste
    Lauf versucht es erneut."""
    try:
        return [_einmal(sender, dict(body0, paare=teil))]
    except Exception as ex:  # noqa: BLE001
        if not _abgelehnt(ex):
            raise
        if len(teil) == 1:
            weg.append(teil[0]["nr"])
            return []
        h = len(teil) // 2
        return _senden(sender, body0, teil[:h], weg) + _senden(sender, body0, teil[h:], weg)


def datei(pfad, trocken=False, stand=None, sender=None):
    """Eine Sitzungsdatei verarbeiten -> Zahlen (dict). sender(body) -> Antwort (Tests); sonst POST an den Server."""
    pfad = os.path.realpath(pfad)
    st = os.stat(pfad)
    stand = _stand_laden() if stand is None else stand
    alt = stand.get(pfad) or {}
    if not trocken and alt.get("size") == st.st_size and alt.get("mtime") == st.st_mtime:
        return {"datei": "unveraendert"}
    with open(pfad, encoding="utf-8", errors="replace") as f:
        meta, paare = zerlegen(f)
    sid = meta["sitzung"] or os.path.splitext(os.path.basename(pfad))[0]
    ab = int(alt.get("nr", -1)) if not trocken else -1
    neu = [p for p in paare if p["nr"] >= ab]           # das letzte Paar erneut (kann gewachsen sein)
    zahlen = {"paare": len(neu), "bloecke": sum(len(p["bloecke"]) for p in neu),
              "zeichen": sum(len(b["text"]) for p in neu for b in p["bloecke"]), "geschwaerzt": meta["geschwaerzt"]}
    if meta["ausgelassen"]:
        zahlen["ausgelassen"] = meta["ausgelassen"]
    if trocken or not neu:
        return zahlen
    projekt = None
    try:
        import saga_hooks
        cfg = saga_hooks.load_config()
        projekt = saga_hooks.project(cfg, meta["cwd"]) if meta["cwd"] else None
    except ImportError:
        cfg = {}
    body0 = {"kanal": KANAL, "sitzung": str(sid)[:200], "client": CLIENT, "zweig": str(meta["zweig"] or "")[:200]}
    if projekt:
        body0["projekt"] = projekt[:200]
    if sender is None:
        import saga_hooks
        url = os.environ.get("SAGA_URL") or cfg.get("url")
        if not url:
            raise LookupError("keine Adresse")
        tok = saga_hooks.token(cfg, 5.0)

        def sender(b):
            return _post(url, tok, b)
    weg = []
    antworten = [a for teil in stapel(neu) for a in _senden(sender, body0, teil, weg)]
    if weg and not antworten:
        raise RuntimeError("alle Paare abgelehnt")          # Stand bleibt: beim naechsten Lauf erneut (z. B. nach Server-Update)
    if weg:
        zahlen["uebersprungen"] = len(weg)
        log(f"{len(weg)} Paare abgelehnt und uebersprungen (Nr. {', '.join(str(x) for x in weg[:20])})")
    stand[pfad] = {"size": st.st_size, "mtime": st.st_mtime, "nr": max(p["nr"] for p in paare)}
    _stand_speichern(stand)
    zahlen["antworten"] = len(antworten)
    zahlen["gesperrt"] = any(isinstance(a, dict) and a.get("gesperrt") for a in antworten)
    return zahlen


def alle(seit=None, trocken=False):
    import glob
    grenze = _ts(seit + "T00:00:00+00:00") if seit else None
    stand = _stand_laden()
    summe = {}
    for p in sorted(glob.glob(os.path.join(PROJEKTE, "*", "*.jsonl"))):
        if grenze and os.path.getmtime(p) < grenze:
            continue
        try:
            z = datei(p, trocken, stand)
        except Exception as ex:  # noqa: BLE001 - eine kaputte Datei haelt die anderen nicht auf
            log(f"Fehler {type(ex).__name__}")
            continue
        for k, v in z.items():
            if isinstance(v, int) and not isinstance(v, bool):
                summe[k] = summe.get(k, 0) + v
        summe["dateien"] = summe.get("dateien", 0) + 1
    return summe


def _pfad_ok(p):
    """Nur Hauptsitzungen unter ~/.claude/projects/<ordner>/<datei>.jsonl (keine Sub-Agenten, keine anderen Orte)."""
    if not isinstance(p, str) or not p.endswith(".jsonl"):
        return False
    rp, root = os.path.realpath(os.path.expanduser(p)), os.path.realpath(PROJEKTE)
    rel = os.path.relpath(rp, root)
    return not rel.startswith("..") and len(rel.split(os.sep)) == 2


def hook():
    """SessionEnd-Hook: stdin lesen, im Hintergrund hochladen, sofort zurueck (nie blockieren, nie Fehler zeigen)."""
    try:
        inp = json.loads(sys.stdin.read(1024 * 1024) or "{}")
    except ValueError:
        inp = {}
    p = inp.get("transcript_path") if isinstance(inp, dict) else None
    if not _pfad_ok(p):
        log("hook: kein gueltiger Pfad")
        os._exit(0)
    if hasattr(os, "fork") and os.fork() > 0:
        os._exit(0)
    try:
        os.setsid()
    except (AttributeError, OSError):
        pass
    try:                            # die Pipes des Hooks freigeben (Claude Code wartet sonst auf EOF); Log geht in die Datei
        nul = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(nul, fd)
        if nul > 2:
            os.close(nul)
    except OSError:
        pass
    try:
        z = datei(p)
        log(f"hook: {z.get('paare', 0)} Paare, {z.get('geschwaerzt', 0)} geschwaerzt, {z.get('uebersprungen', 0)} uebersprungen, "
            f"{z.get('ausgelassen', 0)} Bloecke ausgelassen")
    except Exception as ex:  # noqa: BLE001
        log(f"hook: {type(ex).__name__}")
    os._exit(0)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    trocken = "--trocken" in argv
    args = [a for a in argv if a != "--trocken"]
    if args[0] == "hook":
        hook()
    if args[0] == "datei" and len(args) == 2:
        print(json.dumps(datei(args[1], trocken), ensure_ascii=False))
        return 0
    if args[0] == "alle":
        seit = args[args.index("--seit") + 1] if "--seit" in args and args.index("--seit") + 1 < len(args) else None
        print(json.dumps(alle(seit, trocken), ensure_ascii=False))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
