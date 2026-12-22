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
Dieses Skript richtet KEINEN Hook ein - siehe docs/CLAUDE-CODE-HOOKS.md.

Chats aus claude.ai (Kanal "chat"; Datenexport aus Einstellungen > Datenschutz, ZIP mit conversations.json):
  saga_archiv.py claude-export <zip|ordner|conversations.json> --liste <datei>
        schreibt eine LOKALE Liste (chmod 600) je Chat: uuid, titel, datum, projekt, nachrichten, zeichen, geschwaerzt,
        anfang (erste 300 Zeichen der ersten Nutzer-Nachricht, nach dem Geheimnisfilter), schon_entschieden.
        ACHTUNG: Liste und Auswahl enthalten Titel und Anfaenge der Chats - nie ins Repo, nicht weitergeben.
  saga_archiv.py auswahl <uuid>=rein|sensibel|weg ... [--von <datei.json>] [--erzwingen]
        Entscheidungen in die Auswahl-Datei schreiben (~/.config/saga/archiv-auswahl.json, chmod 600); "weg" bleibt weg,
        ausser mit --erzwingen.
  saga_archiv.py claude-export <quelle> [--trocken] [--neu fragen|rein|sensibel]
        hochladen nach Auswahl: rein = normal, sensibel = mit Sitzungsmarke sitzung_sensibel (kommt bei recall nur auf
        direkte Frage), weg = nie. Ohne Entscheidung (Standard --neu fragen): nicht hochgeladen, nur gezaehlt (uuid in der
        Ausgabe, Titel mit --liste). Stand je Chat (uuid + updated_at) in der Stand-Datei: ein spaeterer Export schickt
        nur Neues.
  Weitere Option: --auswahl <datei> (andere Auswahl-Datei). Anhaenge nur als Vermerk (Dateiname, Groesse), nie ihr Inhalt;
  Bilder als [Bild]; Gedankengaenge (thinking) nie; Ausgaben der Gedaechtnis-Werkzeuge und der Chat-Suche nur als
  Vermerk."""
import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

VERSION = "2"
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
ECHO = ("wake", "recall", "recall_used", "nap", "shadow_report", "recall_eval", "remember",
        "doppel_kandidaten", "doppel_urteil",       # 3916: Doppel-Kandidaten wiederholen Titel und Kurzfassungen
        "archiv_lesen", "archiv_sitzungen")         # 3986: Archiv-Ausgaben (auch aus sensiblen Sitzungen) nie erneut ablegen
ECHO_TEXT = "[Gedächtnis-Ausgabe ausgelassen]"

# --- GEHEIM-ANFANG (gleich in tools/claude-code/saga_archiv.py) ---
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
        sender = _sender(cfg)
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


def _sender(cfg):
    """POST an den Server mit dem Zugang aus hooks.json (wie saga_hooks.py)."""
    import saga_hooks
    url = os.environ.get("SAGA_URL") or cfg.get("url")
    if not url:
        raise LookupError("keine Adresse")
    tok = saga_hooks.token(cfg, 5.0)

    def sender(b):
        return _post(url, tok, b)
    return sender


# --- Chats aus claude.ai (Kanal chat, 2675 Stufe 1b; docs/CLAUDE-CODE-HOOKS.md 7.1) -------------------------------------
# Formate als Adapter (ADAPTER): erkennen(daten) -> bool, gespraeche(daten, kontext) -> je Gespraech ein normales dict oder
# eine Ausnahme (kaputt: gezaehlt, uebersprungen). Ein zweites Format (Browser-Plugin "Chat-Exporter", einzelne Chats) dockt
# hier mit einem eigenen Adapter an - die Paare, der Filter, Auswahl, Stand und Hochladen bleiben gemeinsam.
# Normales Gespraech: {"uuid", "titel", "projekt", "geaendert" (Text fuer den Stand), "erstellt" (ts), "verzweigt",
#   "nachrichten": [{"rolle": "nutzer"|"assistent", "zeit", "uuid", "teile": [{"t": "text", "text"} | {"t": "werkzeug",
#   "name", "input", "id"} | {"t": "ergebnis", "name", "inhalt", "bezug", "fehler"} | {"t": "anhang", "name", "groesse",
#   "bild"} | {"t": "vermerk", "typ"}]}]} - die Nachrichten schon auf dem gewaehlten Pfad (Verzweigungen aufgeloest).
CHAT_KANAL = "chat"
CHAT_CLIENT = CLIENT + " claude.ai-export/1"
AUSWAHL = os.path.expanduser("~/.config/saga/archiv-auswahl.json")
ENTSCHEIDUNGEN = ("rein", "sensibel", "weg")
NEU_MODI = ("fragen", "rein", "sensibel")
ANFANG = 300                         # Zeichen der ersten Nutzer-Nachricht in der Liste
EXPORT_MAX = 2 * 1024 ** 3           # groesste conversations.json (entpackt), die gelesen wird
# Chat: MCP-Werkzeuge ohne "mcp__" (bare oder mit Server-Praefix) und die Chat-Suchen von claude.ai (wiederholen andere
# Chats - auch solche mit "weg"); gleich in saga/memory_archiv.py ECHO_CHAT
ECHO_CHAT = ECHO + ("conversation_search", "recent_chats", "read_conversation")   # 3986: read_conversation
_ECHO_CHAT_RX = _re.compile(r"(?:[A-Za-z0-9 _-]{1,80}(?:__|:|\.|/))?([A-Za-z_]{1,40})")
_BILD_ENDUNG = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "bmp", "tif", "tiff", "svg", "avif"}


def ist_echo_chat(name):
    """recall, saga:recall, saga__recall, mcp__saga__recall, conversation_search ... (Kanal chat)."""
    if not isinstance(name, str):
        return False
    if name.startswith("mcp__"):
        return name.rsplit("__", 1)[-1] in ECHO_CHAT
    m = _ECHO_CHAT_RX.fullmatch(name.strip())
    return bool(m) and m.group(1).lower() in ECHO_CHAT


def _zeit(v):
    """ISO-Zeit (Z, beliebig viele Nachkommastellen, ohne Zone = UTC) oder Zahl (s, ms) -> Sekunden; sonst None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if not _math.isfinite(v) or v <= 0:
            return None
        return float(v) / 1000 if v > 1e12 else float(v)
    if not isinstance(v, str) or not v.strip():
        return None
    st = v.strip().replace("Z", "+00:00").replace("z", "+00:00")
    st = _re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], st, count=1)
    try:
        d = datetime.fromisoformat(st)
    except ValueError:
        return None
    if d.tzinfo is None:
        from datetime import timezone
        d = d.replace(tzinfo=timezone.utc)
    t_ = d.timestamp()
    return t_ if t_ > 0 else None


def _groesse(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0:
        return ""
    if n < 1024:
        return f"{int(n)} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 ** 2:.1f} MB"


def _ist_bild(name, typ, art):
    if isinstance(art, str) and art.lower() == "image":
        return True
    if isinstance(typ, str) and typ.lower().startswith("image/"):
        return True
    return isinstance(name, str) and "." in name and name.rsplit(".", 1)[1].lower() in _BILD_ENDUNG


def _anhaenge(m):
    """attachments/files/files_v2 einer Nachricht -> Teile {"t": "anhang"}; NIE extracted_content oder anderer Inhalt."""
    out, seen = [], set()
    for k in ("attachments", "files", "files_v2"):
        for a in m.get(k) or ():
            if not isinstance(a, dict):
                continue
            name = a.get("file_name") or a.get("name") or ""
            name = name if isinstance(name, str) else ""
            key = (a.get("file_uuid") or a.get("uuid") or "") or name
            if key and key in seen:
                continue
            seen.add(key)
            out.append({"t": "anhang", "name": name[:300], "groesse": a.get("file_size", a.get("size")),
                        "bild": _ist_bild(name, a.get("file_type"), a.get("file_kind"))})
    return out


def _cai_teile(m):
    """Eine claude.ai-Nachricht -> Teile. Bekannte Bloecke: text, thinking (weg), tool_use/*_tool_use, tool_result/
    *_tool_result, image; andere als Vermerk. Ohne Textblock gilt das Feld text (aeltere Exporte)."""
    teile, hat_text = [], False
    for b in m.get("content") if isinstance(m.get("content"), list) else ():
        if not isinstance(b, dict):
            continue
        typ = b.get("type")
        typ = typ if isinstance(typ, str) else ""
        if typ == "text":
            hat_text = True
            if isinstance(b.get("text"), str) and b["text"].strip():
                teile.append({"t": "text", "text": b["text"]})
        elif typ in ("thinking", "redacted_thinking"):
            continue
        elif typ == "tool_use" or typ.endswith("_tool_use"):
            teile.append({"t": "werkzeug", "name": b.get("name"), "input": b.get("input"),
                          "id": b.get("id") or b.get("tool_use_id")})
        elif typ == "tool_result" or typ.endswith("_tool_result"):
            teile.append({"t": "ergebnis", "name": b.get("name"), "inhalt": b.get("content"), "bezug": b.get("tool_use_id"),
                          "fehler": b.get("is_error") is True})
        elif typ == "image":
            teile.append({"t": "anhang", "name": "", "groesse": None, "bild": True})
        else:
            teile.append({"t": "vermerk", "typ": typ})
    if not hat_text and isinstance(m.get("text"), str) and m["text"].strip():
        teile.insert(0, {"t": "text", "text": m["text"]})
    return teile + _anhaenge(m)


def _pfad(msgs):
    """Verzweigungen (bearbeitete oder neu erzeugte Nachrichten): der Pfad zum neuesten Blatt (spaetestes created_at, bei
    Gleichstand das spaetere in der Liste). Ohne parent_message_uuid: die Liste, wie sie ist. -> (Pfad, verzweigt)."""
    if not any(m["parent"] for m in msgs):
        return msgs, False
    by = {m["uuid"]: m for m in msgs if m["uuid"]}
    eltern = {m["parent"] for m in msgs if m["parent"] in by}
    blaetter = [m for m in msgs if m["uuid"] not in eltern]
    if not blaetter:                          # nur ein Kreis: die Liste, wie sie ist
        return msgs, True
    cur = max(blaetter, key=lambda m: (m["zeit"] or 0.0, m["i"]))
    pfad, seen = [], set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        pfad.append(cur)
        cur = by.get(cur["parent"])
    pfad.reverse()
    return pfad, len(blaetter) > 1


class ClaudeAiExport:
    """claude.ai-Datenexport: conversations.json = Liste von Gespraechen {uuid, name, created_at, updated_at, chat_messages:
    [{uuid, sender, text, content, created_at, attachments, files, parent_message_uuid}]}; projects.json {uuid, name}.
    Unbekannte Felder werden uebergangen."""
    name = "claude.ai"

    @staticmethod
    def erkennen(daten):
        return isinstance(daten, list) and (not daten or any(isinstance(g, dict) and "chat_messages" in g for g in daten[:50]))

    @staticmethod
    def gespraech(g, kontext):
        if not isinstance(g, dict) or not isinstance(g.get("uuid"), str) or not g["uuid"].strip():
            raise ValueError("ohne uuid")
        roh = g.get("chat_messages")
        if not isinstance(roh, list):
            raise ValueError("ohne chat_messages")
        msgs, unbekannt = [], 0
        for i, m in enumerate(roh):
            if not isinstance(m, dict):
                raise ValueError("Nachricht")
            rolle = {"human": "nutzer", "user": "nutzer", "assistant": "assistent"}.get(m.get("sender"))
            if rolle is None:                     # system o. ae.: nicht im Archiv, aber gezaehlt
                unbekannt += 1
                continue
            par = m.get("parent_message_uuid")
            msgs.append({"i": i, "uuid": m.get("uuid") if isinstance(m.get("uuid"), str) else None,
                         "parent": par if isinstance(par, str) and par else None, "rolle": rolle,
                         "zeit": _zeit(m.get("created_at")), "teile": _cai_teile(m)})
        pfad, verzweigt = _pfad(msgs)
        # Nachrichten, aus denen nichts ins Archiv kommt (kein Text, kein Werkzeug, kein Anhang - z. B. nur thinking oder Text
        # an einer unbekannten Stelle): nur gezaehlt
        ohne_text = sum(1 for m in pfad if not any(t["t"] in ("text", "werkzeug", "ergebnis", "anhang") for t in m["teile"]))
        proj = None
        pr = g.get("project")
        puid = g.get("project_uuid") or (pr.get("uuid") if isinstance(pr, dict) else None)
        if isinstance(puid, str):
            proj = (kontext.get("projekte") or {}).get(puid)
        if proj is None and isinstance(pr, dict) and isinstance(pr.get("name"), str):
            proj = pr["name"]
        titel = g.get("name") if isinstance(g.get("name"), str) else ""
        return {"uuid": g["uuid"].strip()[:200], "titel": titel, "projekt": proj if isinstance(proj, str) and proj.strip() else None,
                "geaendert": str(g.get("updated_at") or ""), "erstellt": _zeit(g.get("created_at")),
                "verzweigt": verzweigt, "nachrichten": pfad, "ohne_text": ohne_text, "sender_unbekannt": unbekannt}


ADAPTER = (ClaudeAiExport,)                 # Andockpunkt: weitere Formate (z. B. Browser-Plugin) hier anfuegen


def _json_lesen(f, groesse=None):
    if groesse is not None and groesse > EXPORT_MAX:
        raise ValueError("zu gross")
    return json.load(f)


def export_lesen(quelle):
    """ZIP, Ordner oder einzelne JSON-Datei -> (Adapter, Rohliste, kontext). Aus dem ZIP wird nichts entpackt, nur die zwei
    Dateien gelesen; projects.json nur fuer uuid und Name (nie die Projektdokumente)."""
    import zipfile
    conv, proj = None, None
    if os.path.isdir(quelle):
        with open(os.path.join(quelle, "conversations.json"), encoding="utf-8") as f:
            conv = _json_lesen(f, os.path.getsize(os.path.join(quelle, "conversations.json")))
        pp = os.path.join(quelle, "projects.json")
        if os.path.isfile(pp):
            with open(pp, encoding="utf-8") as f:
                proj = _json_lesen(f, os.path.getsize(pp))
    elif zipfile.is_zipfile(quelle):
        import io as _io
        with zipfile.ZipFile(quelle) as z:
            def finde(n):
                k = [i for i in z.infolist() if i.filename == n or i.filename.endswith("/" + n)]
                return min(k, key=lambda i: len(i.filename)) if k else None
            ic, ip = finde("conversations.json"), finde("projects.json")
            if ic is None:
                raise ValueError("keine conversations.json im ZIP")
            with z.open(ic) as f:
                conv = _json_lesen(_io.TextIOWrapper(f, encoding="utf-8"), ic.file_size)
            if ip is not None:
                with z.open(ip) as f:
                    proj = _json_lesen(_io.TextIOWrapper(f, encoding="utf-8"), ip.file_size)
    else:
        with open(quelle, encoding="utf-8") as f:
            conv = _json_lesen(f, os.path.getsize(quelle))
        pp = os.path.join(os.path.dirname(os.path.abspath(quelle)), "projects.json")
        if os.path.basename(quelle) == "conversations.json" and os.path.isfile(pp):
            with open(pp, encoding="utf-8") as f:
                proj = _json_lesen(f, os.path.getsize(pp))
    if isinstance(conv, dict) and isinstance(conv.get("conversations"), list):
        conv = conv["conversations"]
    projekte = {}
    for p_ in proj if isinstance(proj, list) else ():
        if isinstance(p_, dict) and isinstance(p_.get("uuid"), str) and isinstance(p_.get("name"), str):
            projekte[p_["uuid"]] = p_["name"]
    for a in ADAPTER:
        if a.erkennen(conv):
            return a, conv, {"projekte": projekte}
    raise ValueError("unbekanntes Format")


def _chat_ergebnis_text(c):
    """Inhalt eines Werkzeug-Ergebnisses (claude.ai): Text, Bilder als [Bild], andere Bloecke mit Textfeld als Text."""
    if isinstance(c, str):
        return c
    if isinstance(c, dict):
        c = [c]
    out = []
    for b in c if isinstance(c, list) else ():
        if isinstance(b, str):
            out.append(b)
        elif isinstance(b, dict) and b.get("type") == "image":
            out.append("[Bild]")
        elif isinstance(b, dict) and isinstance(b.get("text"), str):
            out.append(b["text"])
        elif isinstance(b, dict):
            typ = _re.sub(r"[^\w.-]", "", str(b.get("type") or ""))[:40] or "?"
            out.append(f"[{typ}]")
    return "\n".join(out)


def _vermerk(typ):
    """Unbekannter Block: nur sein Typ (bereinigt), nie sein Inhalt."""
    return "[Block: " + (_re.sub(r"[^\w.-]", "", str(typ or ""))[:40] or "?") + "]"


def _anhang_text(a):
    """Vermerk statt Inhalt: [Bild] bzw. [Anhang: <Dateiname gefiltert>, <Groesse>]."""
    if a.get("bild"):
        return "[Bild]"
    name = schwaerzen(" ".join(str(a.get("name") or "").split())[:200])[0] or "ohne Namen"
    g = _groesse(a.get("groesse"))
    return f"[Anhang: {name}" + (f", {g}]" if g else "]")


def _chat_urteil(w, name):
    """Entscheidung fuer ein Ergebnis, wenn es zum offenen Aufruf w = [id, name, pruef, geerbt] gehoert: echo / geheim /
    normal (geerbt: strengere Entscheidung aus einer mehrdeutigen Runde)."""
    if ist_echo_chat(name) or (w is not None and ist_echo_chat(w[1])):
        return "echo"
    if w is None:
        return "normal"
    return w[3] or ("geheim" if sensible_quelle(w[2]) else "normal")


def chat_paare(g):
    """Normales Gespraech -> (meta, paare) wie zerlegen(): eine Nutzer-Nachricht + die folgenden Antworten = ein Paar;
    Bloecke geschwaerzt und vorgekuerzt. paare tragen intern "_m" = Index der letzten Nachricht (Stand)."""
    meta = {"geschwaerzt": 0, "ausgelassen": 0}
    paare, cur = [], None
    offen = []                                   # Werkzeugaufrufe ohne Ergebnis: [id, name, pruef, geerbt]
    gruppe_von = {}                              # bei Mehrdeutigkeit verbrauchte id -> die uebrigen Kandidaten ihrer Runde
    zaehler = [0]
    letzte = [g.get("erstellt") or 0.0]

    def neu(zeit, muid=None):
        nonlocal cur
        if not zeit:
            # ohne created_at: Zeit des vorigen Paars (bzw. des Gespraechs) + ein kleiner Versatz aus der Nachrichten-uuid,
            # damit zwei Paare mit gleichem Anfang nicht denselben paar_hash bekommen (stabil ueber Exporte)
            import hashlib
            v = int(hashlib.sha256(str(muid or len(paare)).encode()).hexdigest()[:8], 16) % 997 + 1
            zeit = (letzte[0] or 0.0) + v / 1000.0
        letzte[0] = zeit
        cur = {"nr": len(paare), "zeit": zeit, "bloecke": [], "_m": -1}
        paare.append(cur)

    def add(art, text, name=None, ref=None):
        if cur is None:
            neu(None)
        if not text:
            return
        if len(text) > ROH_MAX:
            text = kopf_ende(text, ROH_MAX)
        t_, n = schwaerzen(text)
        t_, n2 = schnitt(kopf_ende(t_, VOR[art]))
        meta["geschwaerzt"] += n + n2 + (text.count("[GEHEIM:") if art == "werkzeug" else 0)
        b = {"art": art, "text": t_}
        if name:
            b["name"] = name
        if ref:
            b["id" if art == "werkzeug" else "bezug"] = ref
        cur["bloecke"].append(b)

    for mi, m in enumerate(g["nachrichten"]):
        if m["rolle"] == "nutzer":
            neu(m["zeit"], m.get("uuid"))
            if not any(t["t"] == "ergebnis" for t in m["teile"]):
                offen.clear()                    # 3986: neue Frage - offene (auch mehrdeutige) Aufrufe enden mit dem Paar;
                                                 # Ergebnisse in einer Nutzer-Nachricht gehoeren noch zu den Aufrufen davor
            texte = [t["text"].strip() for t in m["teile"] if t["t"] == "text" and t["text"].strip()]
            texte += [_anhang_text(t) for t in m["teile"] if t["t"] == "anhang"]
            texte += [_vermerk(t.get("typ")) for t in m["teile"] if t["t"] == "vermerk"]
            add("nutzer", "\n".join(texte))
        for t in m["teile"]:
            if m["rolle"] == "nutzer" and t["t"] in ("text", "anhang", "vermerk"):
                continue
            if t["t"] == "text":
                add("text", t["text"].strip())
            elif t["t"] == "anhang":
                add("text", _anhang_text(t))
            elif t["t"] == "vermerk":
                add("text", _vermerk(t.get("typ")))
            elif t["t"] == "werkzeug":
                name = str(t.get("name") or "?")[:100]
                zaehler[0] += 1
                wid = _ref(t.get("id")) or f"w{zaehler[0]}"
                roh = t.get("input") if isinstance(t.get("input"), dict) else {}
                eing = werkzeug_text(name, t.get("input"))
                pruef = str(roh.get("command") or roh.get("file_path") or roh.get("path") or "")[:ROH_MAX] or eing
                offen.append([wid, name, pruef, None])      # [id, name, pruef, geerbte Entscheidung]
                add("werkzeug", eing or "-", name=name, ref=wid)
            elif t["t"] == "ergebnis":
                bez = _ref(t.get("bezug"))
                ziel = next((w for w in offen if w[0] == bez), None) if bez else None
                kand = [ziel] if ziel is not None else []
                rest = [w for w in gruppe_von.pop(bez, []) if w in offen] if bez and ziel is None else []
                if rest:
                    # 3986: expliziter Bezug auf einen Aufruf, der bei einer vermuteten Zuordnung als verbraucht galt - dann
                    # gehoerte das fruehere Ergebnis zu einem der uebrigen; einen davon schliessen, so streng wie die Runde
                    # (die uebrigen tragen nach einer mehrdeutigen Zuordnung die strenge Entscheidung)
                    offen.remove(rest[0])
                    gruppe_von[rest[0][0]] = rest[1:]    # kommt spaeter dessen eigener Bezug, war es einer der uebrigen
                    u = {_chat_urteil(w, t.get("name")) for w in rest}
                    if "echo" in u:
                        add("ergebnis", ECHO_TEXT, ref=bez)
                    elif "geheim" in u:
                        meta["geschwaerzt"] += 1
                        add("ergebnis", "[GEHEIM:datei]", ref=bez)
                    else:
                        s_ = _chat_ergebnis_text(t.get("inhalt"))
                        add("ergebnis", ("Fehler: " if t.get("fehler") else "") + s_ if s_ else "", ref=bez)
                    continue
                if bez and ziel is None and not any(w[0] == bez for w in offen):
                    # 3986: Bezug auf einen Aufruf, der im Export fehlt - wie der Server ("steht sein Aufruf gar nicht im Paar,
                    # wird es immer ersetzt"): nie einem anderen Aufruf zuordnen, Inhalt nie senden
                    meta["geschwaerzt"] += 1
                    add("ergebnis", "[GEHEIM:datei]", ref=bez)
                    continue
                if ziel is None:
                    # 3986: ohne (bekannten) Bezug: gleicher Name (ohne Gross/Klein; sonst alle offenen Aufrufe). Ein Kandidat
                    # oder alle mit derselben Entscheidung: zuordnen (Bezug gesetzt). Sonst mehrdeutig: kein Bezug, die
                    # strengste Entscheidung; ein Kandidat gilt als verbraucht, die uebrigen erben die strenge Entscheidung -
                    # so kann die Ausgabe von "cat .env" nie als Ergebnis eines harmlosen "ls" durchgehen, und die Runde
                    # bleibt nach ihren Ergebnissen nicht offen (ein spaeteres pwd ist wieder eindeutig).
                    nm = str(t.get("name") or "").casefold()
                    kand = [w for w in offen if w[1].casefold() == nm] if nm else []
                    kand = kand or list(offen)
                    bez = None
                    if kand and len({_chat_urteil(w, t.get("name")) for w in kand}) == 1:
                        ziel = kand[0]
                urteile = {_chat_urteil(w, t.get("name")) for w in kand} or {_chat_urteil(None, t.get("name"))}
                urteil = "echo" if "echo" in urteile else "geheim" if "geheim" in urteile else "normal"
                if ziel is not None:
                    if len(kand) > 1:
                        gruppe_von[ziel[0]] = [w for w in kand if w is not ziel]
                    offen.remove(ziel)
                    bez = ziel[0] if not ziel[3] or _ref(t.get("bezug")) else None   # geerbt: Zuordnung nur vermutet
                elif kand:
                    offen.remove(kand[0])
                    gruppe_von[kand[0][0]] = kand[1:]
                    for w in kand[1:]:
                        w[3] = urteil if w[3] != "echo" else w[3]
                if urteil == "echo":
                    add("ergebnis", ECHO_TEXT, ref=bez)
                elif urteil == "geheim":
                    meta["geschwaerzt"] += 1
                    add("ergebnis", "[GEHEIM:datei]", ref=bez)
                else:
                    s_ = _chat_ergebnis_text(t.get("inhalt"))
                    add("ergebnis", ("Fehler: " if t.get("fehler") else "") + s_ if s_ else "", ref=bez)
        if cur is not None:
            cur["_m"] = mi
    paare = [p for p in paare if p["bloecke"]]
    for i, p in enumerate(paare):
        p["nr"] = i
        meta["ausgelassen"] += begrenzen(p)
    return meta, paare


def _kette(g, bis):
    import hashlib
    return hashlib.sha256("\n".join(str(m.get("uuid") or "") for m in g["nachrichten"][:bis]).encode()).hexdigest()[:32]


def _datei_600(pfad, daten):
    """JSON schreiben, nur fuer den Besitzer lesbar (auch wenn die Datei vorher offener war)."""
    pfad = os.path.abspath(os.path.expanduser(pfad))
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(daten, f, ensure_ascii=False, indent=1)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, pfad)
    os.chmod(pfad, 0o600)


def _im_git(pfad):
    """Liegt der Pfad in einem Git-Arbeitsbaum unterhalb des Home-Ordners (z. B. ~/src/saga)? Liste und Auswahl gehoeren
    nie in ein Repo. Ein Repo im Home-Ordner selbst (Dotfiles) zaehlt nicht, sonst ginge kein Pfad unter ~."""
    home = os.path.realpath(os.path.expanduser("~"))
    d = os.path.realpath(os.path.dirname(os.path.abspath(os.path.expanduser(pfad))))
    while d != home:
        if os.path.exists(os.path.join(d, ".git")):
            return True
        n = os.path.dirname(d)
        if n == d:
            return False
        d = n
    return False


def auswahl_laden(pfad=None):
    """Auswahl-Datei -> {uuid: "rein"|"sensibel"|"weg"} (fehlt sie: leer). Ungueltige Werte: ValueError (nie raten).
    Zu offene Rechte werden auf 600 gesetzt."""
    pfad = os.path.expanduser(pfad or AUSWAHL)
    try:
        st = os.stat(pfad)
    except OSError:
        return {}
    if st.st_mode & 0o077:
        os.chmod(pfad, 0o600)
    with open(pfad, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, dict) and isinstance(d.get("auswahl"), dict):
        d = d["auswahl"]
    if not isinstance(d, dict):
        raise ValueError("Auswahl: kein Objekt")
    out = {}
    for k, v in d.items():
        if k.startswith("_"):                     # Kommentare
            continue
        if v not in ENTSCHEIDUNGEN:
            raise ValueError("Auswahl: ungueltiger Wert")
        out[k] = v
    return out


def auswahl_speichern(d, pfad=None):
    pfad = pfad or AUSWAHL
    if _im_git(pfad):
        raise ValueError("Auswahl-Datei liegt in einem Git-Repo")
    _datei_600(pfad, {"_hinweis": "Lokal, nicht ins Repo: Entscheidung je claude.ai-Chat (uuid) rein | sensibel | weg",
                      "auswahl": dict(sorted(d.items()))})


def auswahl_setzen(paare_, pfad=None, erzwingen=False):
    """uuid=wert ... in die Auswahl-Datei. "weg" bleibt weg (ausser erzwingen). -> Zahlen."""
    d = auswahl_laden(pfad)
    z = {"gesetzt": 0, "weg_bleibt": 0}
    for uuid, wert in paare_:
        if wert not in ENTSCHEIDUNGEN or not uuid or len(uuid) > 200:
            raise ValueError("ungueltig: uuid=rein|sensibel|weg")
        if d.get(uuid) == "weg" and wert != "weg" and not erzwingen:
            z["weg_bleibt"] += 1
            continue
        d[uuid] = wert
        z["gesetzt"] += 1
    auswahl_speichern(d, pfad)
    return z


def _iso_lokal(ts_):
    return datetime.fromtimestamp(ts_).isoformat(timespec="minutes") if ts_ else None


def _gespraeche(quelle, z):
    """Alle Gespraeche des Exports normal, kaputte gezaehlt (z["kaputt"]) und uebersprungen."""
    adapter, roh, kontext = export_lesen(quelle)
    out = []
    for g in roh:
        try:
            n = adapter.gespraech(g, kontext)
            out.append((n, chat_paare(n)))
        except Exception:  # noqa: BLE001 - ein kaputtes Gespraech haelt die anderen nicht auf
            z["kaputt"] += 1
    return out


def liste(quelle, ziel, auswahl_pfad=None):
    """--liste: lokale JSON-Datei (600) zum Entscheiden; Ausgabe nur Zahlen."""
    if _im_git(ziel):
        raise ValueError("Liste liegt in einem Git-Repo - bitte ausserhalb ablegen")
    ausw = auswahl_laden(auswahl_pfad)
    z = {"gespraeche": 0, "kaputt": 0, "unentschieden": 0}
    eintraege = []
    for g, (meta, paare) in _gespraeche(quelle, z):
        z["gespraeche"] += 1
        zeiten = [m["zeit"] for m in g["nachrichten"] if m["zeit"]]
        erst = next((b["text"] for p in paare for b in p["bloecke"] if b["art"] == "nutzer"), "")
        eintraege.append({"uuid": g["uuid"], "titel": schwaerzen(g["titel"])[0][:300],
                          "datum": {"erste": _iso_lokal(min(zeiten)) if zeiten else None,
                                    "letzte": _iso_lokal(max(zeiten)) if zeiten else None},
                          "projekt": schwaerzen(g["projekt"])[0][:200] if g["projekt"] else None,
                          "nachrichten": len(g["nachrichten"]), "verzweigt": g["verzweigt"],
                          "zeichen": sum(len(b["text"]) for p in paare for b in p["bloecke"]),
                          "geschwaerzt": meta["geschwaerzt"], "ohne_text": g.get("ohne_text", 0),
                          "sender_unbekannt": g.get("sender_unbekannt", 0), "anfang": erst[:ANFANG],
                          "schon_entschieden": ausw.get(g["uuid"])})
        if g["uuid"] not in ausw:
            z["unentschieden"] += 1
    _datei_600(ziel, {"_hinweis": "Lokal, nicht ins Repo und nicht weitergeben: Titel und Anfaenge der Chats (gefiltert).",
                      "quelle": "claude.ai", "kaputt": z["kaputt"], "gespraeche": eintraege})
    return z


class ServerZuAlt(RuntimeError):
    """Der Server kennt die Sitzungsmarke nicht (vor Migration 60): ein "sensibel"-Chat wuerde still ohne Marke abgelegt."""


MELDUNG_ALT = ("Der Server kennt die Sitzungsmarke sitzung_sensibel noch nicht (Saga vor 2675 Stufe 1b). Nichts hochgeladen - "
               "erst den Server aktualisieren.")


def _verbindung(cfg):
    """-> (sender(body) -> Antwort, probe() -> HTTP-Status der Faehigkeitsprobe) mit dem Zugang aus hooks.json."""
    import ssl
    import urllib.error
    import urllib.request
    import saga_hooks
    url = os.environ.get("SAGA_URL") or cfg.get("url")
    if not url:
        raise LookupError("keine Adresse")
    tok = saga_hooks.token(cfg, 5.0)

    def sender(b):
        return _post(url, tok, b)

    def probe():
        rq = urllib.request.Request(url.rstrip("/") + "/api/v1/memory/archiv/markieren", data=_bytes({"sitzungen": [], "sensibel": True}),
                                    method="POST", headers={"Authorization": "Bearer " + tok, "Accept": "application/json",
                                                            "Content-Type": "application/json", "User-Agent": CLIENT})
        opener = urllib.request.build_opener(saga_hooks._NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        try:
            with opener.open(rq, timeout=30) as r:
                return r.status
        except urllib.error.HTTPError as ex:
            return ex.code
    return sender, probe


def _probe_pruefen(probe):
    """Faehigkeitsprobe: markieren mit leerer Liste -> der neue Server antwortet 400 (ungueltige Angabe). 405/404 = Endpunkt
    fehlt (alter Server); alles andere ebenfalls Abbruch - lieber nichts hochladen als still ohne Marke."""
    st = probe()
    if st != 400:
        raise ServerZuAlt(MELDUNG_ALT if st in (404, 405) else f"Faehigkeitsprobe unerwartet (HTTP {st}) - nichts hochgeladen.")


def claude_export(quelle, trocken=False, neu="fragen", auswahl_pfad=None, stand=None, sender=None, probe=None):
    """Chats nach Auswahl hochladen (Kanal chat). -> Zahlen (bei trocken nur Zahlen, sonst dazu die uuids der
    unentschiedenen). sender(body) -> Antwort, probe() -> HTTP-Status (Tests); sonst POST an den Server.
    Erst wird geplant, dann gesendet: steht ein "sensibel"-Chat im Plan, prueft eine Faehigkeitsprobe VOR dem ersten Upload,
    ob der Server die Marke kennt (sonst ServerZuAlt, nichts gesendet, kein Stand). Jede Antwort zu einem "sensibel"-Chat
    muss sitzung_sensibel: true nennen, sonst ServerZuAlt (Stand dieses Chats bleibt ungeschrieben)."""
    if neu not in NEU_MODI:
        raise ValueError("--neu fragen|rein|sensibel")
    ausw = auswahl_laden(auswahl_pfad)
    stand = _stand_laden() if stand is None else stand
    z = {k: 0 for k in ("gespraeche", "kaputt", "rein", "sensibel", "weg", "unentschieden", "leer", "unveraendert", "gesendet",
                        "paare", "bloecke", "zeichen", "geschwaerzt", "uebersprungen", "ausgelassen", "gesperrt",
                        "marke_bleibt", "weg_schon_hochgeladen", "ohne_text", "sender_unbekannt")}
    offen, neu_ent, plan = [], {}, []
    for g, (meta, paare) in _gespraeche(quelle, z):
        z["gespraeche"] += 1
        z["ohne_text"] += g.get("ohne_text", 0)
        z["sender_unbekannt"] += g.get("sender_unbekannt", 0)
        key = "chat:" + g["uuid"]
        alt = stand.get(key) if isinstance(stand.get(key), dict) else {}
        ent = ausw.get(g["uuid"])
        if ent == "weg":
            z["weg"] += 1
            if alt:
                z["weg_schon_hochgeladen"] += 1
            continue
        if ent is None:
            if neu == "fragen":
                z["unentschieden"] += 1
                offen.append(g["uuid"])
                continue
            ent = neu_ent[g["uuid"]] = neu
        z[ent] += 1
        if not paare:
            z["leer"] += 1
            continue
        if alt.get("marke") == "sensibel" and ent == "rein":
            z["marke_bleibt"] += 1                # klebrig: zurueck nur ueber archiv_markieren
        n_alt = alt.get("n") if isinstance(alt.get("n"), int) else 0
        gleich = alt.get("geaendert") == g["geaendert"] and 0 < n_alt <= len(g["nachrichten"]) \
            and alt.get("kette") == _kette(g, n_alt)
        if gleich and n_alt == len(g["nachrichten"]) and (alt.get("marke") == ent or ent == "rein"):
            z["unveraendert"] += 1
            continue
        if gleich or (n_alt and alt.get("kette") == _kette(g, n_alt)):
            senden = [p for p in paare if p["_m"] >= n_alt - 1] or paare[-1:]   # nur Neues (letztes Paar kann gewachsen sein)
        else:
            senden = paare                                                    # Pfad geaendert (Verzweigung): alles, Server erkennt Doppel
        z["paare"] += len(senden)
        z["bloecke"] += sum(len(p["bloecke"]) for p in senden)
        z["zeichen"] += sum(len(b["text"]) for p in senden for b in p["bloecke"])
        z["geschwaerzt"] += meta["geschwaerzt"]
        z["ausgelassen"] += meta["ausgelassen"]
        plan.append((g, ent, senden))
    if not trocken and plan:
        if sender is None:
            try:
                import saga_hooks
                cfg = saga_hooks.load_config()
            except ImportError:
                cfg = {}
            sender, probe0 = _verbindung(cfg)
            probe = probe or probe0
        if any(ent == "sensibel" for _, ent, _ in plan):
            if probe is None:
                raise ServerZuAlt("Faehigkeitsprobe fehlt - nichts hochgeladen.")
            _probe_pruefen(probe)
    for g, ent, senden in plan if not trocken else ():
        body0 = {"kanal": CHAT_KANAL, "sitzung": g["uuid"], "client": CHAT_CLIENT}
        if g["projekt"]:
            body0["projekt"] = g["projekt"][:200]
        if ent == "sensibel":
            body0["sitzung_sensibel"] = True
        weg = []
        teile = [[{k: v for k, v in p.items() if k != "_m"} for p in s_] for s_ in stapel(senden)]
        antworten = [a for teil in teile for a in _senden(sender, body0, teil, weg)]
        if weg and not antworten:
            z["uebersprungen"] += len(weg)
            log("claude-export: ein Gespraech ganz abgelehnt")
            continue                                  # Stand bleibt: beim naechsten Lauf erneut
        if ent == "sensibel" and not all(isinstance(a, dict) and a.get("sitzung_sensibel") is True for a in antworten):
            log("claude-export: Server bestaetigt die Marke nicht - Abbruch")
            raise ServerZuAlt(MELDUNG_ALT.replace("Nichts hochgeladen", "Abgebrochen, Stand dieses Chats nicht gespeichert"))
        z["uebersprungen"] += len(weg)
        z["gesendet"] += 1
        if any(isinstance(a, dict) and a.get("gesperrt") for a in antworten):
            z["gesperrt"] += 1
        stand["chat:" + g["uuid"]] = {"geaendert": g["geaendert"], "n": len(g["nachrichten"]),
                                      "kette": _kette(g, len(g["nachrichten"])), "marke": ent}
        _stand_speichern(stand)
        if g["uuid"] in neu_ent:
            ausw[g["uuid"]] = ent
            auswahl_speichern(ausw, auswahl_pfad)
    log("claude-export: " + ", ".join(f"{k} {v}" for k, v in z.items() if v))
    if not trocken and offen:
        z["unentschieden_uuids"] = offen[:100]
    return z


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
    if args[0] in ("claude-export", "auswahl"):
        try:
            return _chat_main(args, trocken)
        except (OSError, ValueError, LookupError, ServerZuAlt) as ex:
            # nur der Typ und eine feste Meldung (keine Inhalte); ValueError-/ServerZuAlt-Texte stammen aus diesem Skript
            print(json.dumps({"fehler": type(ex).__name__,
                              "meldung": str(ex)[:300] if isinstance(ex, (ValueError, ServerZuAlt)) else ""}, ensure_ascii=False))
            if isinstance(ex, ServerZuAlt):
                print("FEHLER: " + str(ex), file=sys.stderr)
            return 1
    print(__doc__)
    return 2


def _opt(args, name):
    """--name wert aus args nehmen -> wert (oder None)."""
    if name not in args:
        return None
    i = args.index(name)
    if i + 1 >= len(args):
        raise ValueError(name + " ohne Wert")
    v = args[i + 1]
    del args[i:i + 2]
    return v


def _chat_main(args, trocken):
    args = list(args)
    ausw = _opt(args, "--auswahl")
    if args[0] == "auswahl":
        erzw = "--erzwingen" in args
        args = [a for a in args if a != "--erzwingen"]
        von = _opt(args, "--von")
        paare_ = []
        if von:
            with open(von, encoding="utf-8") as f:
                d = json.load(f)
            d = d.get("auswahl", d) if isinstance(d, dict) else d
            if not isinstance(d, dict):
                raise ValueError("--von: kein Objekt uuid -> wert")
            paare_ += [(k, v) for k, v in d.items() if not k.startswith("_")]
        for a in args[1:]:
            if "=" not in a:
                raise ValueError("uuid=rein|sensibel|weg")
            k, v = a.split("=", 1)
            paare_.append((k.strip(), v.strip()))
        print(json.dumps(auswahl_setzen(paare_, ausw, erzw), ensure_ascii=False))
        return 0
    ziel = _opt(args, "--liste")
    neu = _opt(args, "--neu") or "fragen"
    if len(args) != 2:
        raise ValueError("claude-export <zip|ordner|conversations.json>")
    if ziel:
        print(json.dumps(liste(args[1], ziel, ausw), ensure_ascii=False))
    else:
        print(json.dumps(claude_export(args[1], trocken, neu, ausw), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
