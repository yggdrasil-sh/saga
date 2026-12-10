"""Geheimnisfilter fuer das Gedaechtnis-Archiv (2675, docs/MEMORY.md 15.3): schwaerzt Tokens, Passwoerter, private Schluessel,
.env-Werte und bekannte Werte des Servers, BEVOR ein Stueck abgelegt wird. Lieber zu viel als zu wenig.

Der Block zwischen "GEHEIM-ANFANG" und "GEHEIM-ENDE" ist reine Standardbibliothek und steht Zeichen fuer Zeichen gleich im
Client tools/claude-code/saga_archiv.py (der filtert vor dem Senden; verbindlich ist der Server). tests/gedaechtnis_archiv_geheim.py
prueft die Gleichheit und die Faelle in tests/vectors/archiv_geheim.json. Ersatz: "[GEHEIM:<art>]". Werte erscheinen nie im
Log. bekannte_werte(uid) (nur Server) sammelt die Geheimnisse, die der Server kennt: auth.SECRET_FIELDS (entschluesselt),
Umgebungsvariablen mit verdaechtigem Namen, das Passwort aus DATABASE_URL und die eigenen Zugangsdaten des Kontos."""
import os
import threading
import time
from urllib.parse import urlparse

# --- GEHEIM-ANFANG (gleich in tools/claude-code/saga_archiv.py) ---
import base64 as _b64
import math as _math
import re as _re
from urllib.parse import quote as _quote, quote_plus as _quote_plus

GEHEIM_VERSION = 2
BEKANNT_MIN = 8                     # bekannte Werte erst ab so vielen Zeichen (kuerzere treffen zu viel Fliesstext)
_I = _re.I


def _marke(art):
    return "[GEHEIM:" + art + "]"


# Ganze Bloecke (private Schluessel): bis zum passenden Ende oder - fehlt es (abgeschnittene Ausgabe) - bis zum Textende
BLOECKE = (
    ("schluessel", _re.compile(r"-----BEGIN ([A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?)-----.*?(?:-----END \1-----|\Z)", _re.S)),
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
    ("jwt", _re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("saga", _re.compile(r"\b(?:sga|sgo|hkd|hk|sgr)_[A-Za-z0-9_-]{32,}")),
    ("hash", _re.compile(r"\$(?:apr1|2[abxy]|1|5|6|y|argon2(?:id|i|d))\$[^\s:\"']{8,}")),     # htpasswd/shadow/bcrypt/argon2
)
# Kopfzeilen und Befehlszeilen: Gruppe 1 bleibt stehen, Gruppe 2 wird ersetzt
KOEPFE = (
    ("header", _re.compile(r"((?:proxy-)?authorization\s*[:=]\s*[\"']?(?:(?:bearer|basic|token|bot|digest|apikey)\s+)?)"
                           r"([^\s\"',;]+)", _I)),
    ("header", _re.compile(r"(\bbearer\s+)([A-Za-z0-9._~+/=-]{12,})", _I)),
    ("header", _re.compile(r"((?:set-)?cookie\s*:\s*)([^\n\"']+)", _I)),
    ("header", _re.compile(r"(x-(?:api|auth|access)-(?:key|token)\s*[:=]\s*[\"']?)([^\s\"']+)", _I)),
    ("wert", _re.compile(r"((?:\s-u[ \t]*|--user(?:=|[ \t]+))[\"']?[^\s:\"'@]+:)([^\s\"']+)")),
    ("url", _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>\[]{0,200}:)([^\s@/\"'<>]+)(?=@)", _I)),
    ("url", _re.compile(r"([?&](?:access_token|refresh_token|id_token|token|api_key|apikey|key|secret|client_secret|password|"
                        r"passwd|pwd|sig|signature|auth)=)([^&\s\"'#]+)", _I)),
    ("wert", _re.compile(r"(--(?:password|passwd|pass|token|secret|api-key|apikey|auth-token|access-token|setup-key|auth-?key|psk)"
                         r"(?:=|\s+))([^\s-][^\s]*)", _I)),
    ("wert", _re.compile(r"(\bsshpass\s+-p\s*)(\S+)")),
    ("wert", _re.compile(r"(\bmysql(?:dump)?\b[^\n]*?\s-p)([^\s-]\S*)")),
    # 2675 Pruefung: weitere Befehlszeilen mit Passwort als Argument
    ("wert", _re.compile(r"(\bdocker\s+login\b[^\n]*?\s-p[ \t]*)([^\s-]\S*)")),
    ("wert", _re.compile(r"(\b(?:echo|printf)\s+(?:-n\s+)?[\"']?)([^\s\"'|]+)(?=[\"']?[ \t]*\|[^\n]*--password-stdin)")),
    ("wert", _re.compile(r"(\bldap\w*\b[^\n]*?\s-w[ \t]*)([^\s-]\S*)")),
    ("wert", _re.compile(r"((?:\s-U[ \t]*|--user(?:=|[ \t]+))[\"']?[^\s%\"']+%)([^\s\"']+)")),
    ("wert", _re.compile(r"(\bhtpasswd(?=[^\n]*\s-[a-zA-Z]*b)(?:\s+-[a-zA-Z]+)*\s+\S+\s+\S+\s+)([^\s-]\S*)")),
    ("wert", _re.compile(r"(\bnmcli\b[^\n]*?\s(?:password|psk|wifi-sec\.psk|802-1x\.password)\s+[\"']?)([^\s\"']+)", _I)),
    ("wert", _re.compile(r"(\b(?:password|identified\s+by)\s+')([^'\n]{1,400})(?=')", _I)),
    ("wert", _re.compile(r"(\blogin\s+\S+\s+password\s+)(\S+)")),
    ("wert", _re.compile(r"(^[ \t]*password[ \t]+)(\S+)[ \t]*$", _re.M)),
    ("wert", _re.compile(r"(^[^\s:]+:(?:\d{1,5}|\*):[^\s:]+:[^\s:]+:)(\S+)$", _re.M)),
    ("wert", _re.compile(r"(\b(?:passwort|kennwort|password|passphrase|pw)\s+(?:ist|lautet|war|is|was|:)\s+[\"'„“]?)"
                         r"([^\s\"'“”,;]+)", _I)),
)
# Benutzerteil einer Adresse ohne Doppelpunkt (https://TOKEN@host): nur wenn er wie ein Schluessel aussieht
URL_TOKEN = _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://)([^\s:/@\"'<>]{16,200})(?=@)", _I)
# Woerter, die nach "Passwort ist" kein Passwort sind
_KEIN_WERT = {"falsch", "richtig", "korrekt", "abgelaufen", "leer", "ungueltig", "ungültig", "gesetzt", "geaendert", "geändert",
              "nicht", "noch", "zu", "das", "der", "die", "ein", "eine", "jetzt", "dasselbe", "gleich", "wrong", "correct", "expired",
              "empty", "invalid", "set", "not", "too", "still", "the", "a", "an", "now", "same", "required", "pflicht", "optional",
              "neu", "new", "alt", "old", "geheim", "secret", "sicher", "secure", "schwach", "weak", "stark", "strong", "hier",
              "here", "unten", "oben", "below", "above", "bekannt", "known", "unbekannt", "unknown"}
# Name einer Zuweisung, deren Wert geschwaerzt wird (author/authority sind keine Geheimnisse)
_NAME_KW = (r"(?:passw(?:or)?d|passwort|kennwort|passphrase|(?<![a-z])pass(?![a-z])|(?<![a-z])pw(?![a-z])|psk|pwd|secret|geheim|"
            r"token|api[_-]?key|apikey|private[_-]?key|credential|auth(?!or)|cookie|session[_-]?(?:id|key|secret)|salt|dsn|"
            r"conn(?:ection)?[_-]?str(?:ing)?)")
# Ganzer Bezeichner (Wortanfang, hoechstens 80 Zeichen), der ein Stichwort enthaelt. Der Bezeichner wird ueber
# (?=(?P<nm>...))(?P=nm) am Stueck genommen (wie eine atomare Gruppe): scheitert der Rest, wird nicht zurueckverfolgt
# (Laufzeit bei langen Texten). Achtung: die Gruppe nm zaehlt mit - der Wert ist darum immer die LETZTE Gruppe.
NAME = (r"(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]{0,40}?" + _NAME_KW + r")(?=(?P<nm>[A-Za-z0-9_.-]{1,80}))(?P=nm)")
_VORAB = _re.compile(r"pass|pw|psk|pwd|secret|geheim|token|api|key|private|credential|auth|cookie|session|salt|dsn|conn|"
                     r"kennwort", _I)
_TRENNER = _re.compile("[=:\uff1d\uff1a]")
_START = r"(?:^|(?<=[\s;,{(:\"'|&=\x00]))"           # davor: Zeilenanfang, Trenner, grep-Ausgabe (datei:12:), "...", NUL
_GLEICH = r"\s*(?:[=\uff1d]|[:\uff1a](?!//))[ \t\u00a0\u3000]*"   # = : (auch Vollbreite), danach auch NBSP
ZUWEISUNGEN = (
    # "key": "wert" - auch offen bis zum Zeilenende (abgeschnittene Ausgabe: "api_key": "pLIix6ME)
    ("wert", _re.compile(r"(\"" + NAME + r"\"\s*:\s*\")((?:[^\"\\\n]|\\.){1,4000})(?=\"|$)", _I | _re.M)),
    ("wert", _re.compile(r"('" + NAME + r"'\s*:\s*')([^'\n]{1,4000})(?=')", _I)),
    # JSON in JSON ({\"password\":\"x\"})
    ("wert", _re.compile(r"(\\+\"" + NAME + r"\\+\"\s*:\s*\\+\")([^\\\"\n]{1,4000})(?=\\+\")", _I)),
    # KEY=wert / key: wert (ein Durchlauf, Faelle in zuw_haupt): Wert in Anfuehrungszeichen ganz (auch Passphrasen mit
    # Leerzeichen), App-Passwort "abcd efgh ijkl mnop", sonst bis zum naechsten Trenner
    ("haupt", _re.compile(r"(?P<k>" + _START + r"(?:export\s+|\$env:)?" + NAME + _GLEICH + r")(?:\"(?P<dq>[^\"\n]{1,400})(?=\")|"
                          r"'(?P<sq>[^'\n]{1,400})(?=')|(?P<app>[a-z]{4}(?: [a-z]{4}){3})\b|(?P<o>[\"']?)(?P<v>[^\s\"',;(][^\s\"',;]*))",
                          _I | _re.M)),
    ("wert", _re.compile(r"(\bset\s+-x\s+" + NAME + r"[ \t]+[\"']?)([^\s\"',;]+)", _I)),
    ("wert", _re.compile(r"(\bauth\s*=\s*\(\s*[\"'][^\"'\n]*[\"']\s*,\s*[\"'])([^\"'\n]{1,400})(?=[\"'])", _I)),   # auth=('u', 'pw')
    # Beschriftete Zeilen: TOTP-Schluessel, Wiederherstellungscodes (Rest der Zeile bzw. die folgenden Code-Zeilen)
    ("wert", _re.compile(r"((?:geheime[rs]?[ \t]+schl(?:ü|ue)ssel|setup-?key|secret[ \t]+key|totp[ \t]+secret)[ \t]*:[ \t]*)"
                         r"([A-Za-z0-9][A-Za-z0-9 ]{7,120}[A-Za-z0-9])", _I)),
    ("wert", _re.compile(r"((?:recovery|backup|wiederherstellungs?)[- ]?codes?[ \t]*:?[ \t]*\n)"
                         r"((?:[ \t]*[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12})+[ \t]*(?:\n|$))+)", _I)),
)
# Vorpruefung (Laufzeit): eine Regel laeuft nur, wenn eines dieser Woerter (klein) im Text steht - in der Reihenfolge der
# Listen; None = immer. Die Woerter sind Pflichtteile der jeweiligen Regel.
_TORE_BLOECKE = (("-----begin",), ("putty-user-key",), ("age-secret-key",))
_TORE_TOKENS = {"github": ("gh", "github_pat"), "anthropic": ("sk-ant",), "openai": ("sk-",), "slack": ("xox", "xapp", "hooks.slack"),
                "aws": ("akia", "asia", "agpa", "aida", "aroa", "anpa"), "google": ("aiza",), "gitlab": ("glpat",),
                "huggingface": ("hf_",), "npm": ("npm_",), "stripe": ("_live_", "_test_"), "sendgrid": ("sg.",),
                "telegram": (":aa",), "jwt": ("eyj",), "saga": ("_",), "hash": ("$",)}
_TORE_KOEPFE = (("authoriz",), ("bearer",), ("cookie",), ("x-",), ("-u",), ("://",), ("?", "&"), ("--",), ("sshpass",), ("mysql",),
                ("docker",), ("password-stdin",), ("ldap",), ("%",), ("htpasswd",), ("nmcli",), ("'",), ("login",), ("password",),
                (":",), ("passwort", "kennwort", "password", "passphrase", "pw"))
_TORE_ZUW = (('"',), ("'",), ('\\"',), None, ("set",), ("auth",), ("schl", "key", "totp"), ("code",))
# Markdown-Tabelle | DB_PASSWORD | x |: nur Werte, die nach Passwort aussehen (mindestens 6 Zeichen, zwei Zeichenklassen)
TABELLE = _re.compile(r"(\|[ \t]*" + NAME + r"[ \t]*\|[ \t]*)([^\s|]{6,400})", _I)
# Token-Anfang am Schnitt (abgeschnittene Ausgabe): der Rest hinter dem Praefix wird geschwaerzt
_SCHNITT_TOKEN = _re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|glpat-|xox[abprse]-|xapp-|hf_|npm_|AKIA|ASIA|AIza|eyJ|SG\.|"
                             r"(?:sga|sgo|hkd|hk|sgr)_)[A-Za-z0-9_.-]*$")
_SCHNITT_WERT = _re.compile(r"(" + NAME + r"[\"']?" + _GLEICH + r"[\"']?|--(?:password|passwd|pass|token|secret|api-key|apikey)"
                            r"[ \t=]+)([^\s\"']+)$", _I)
SCHNITT = "[… "                                     # Beginn der Kuerzungsmarke (kopf_ende, kuerzen)


def schnitt(s, ende=False):
    """Nach dem Kuerzen: ein offener Wert vor einer Schnittkante (Kuerzungsmarke; mit ende=True auch das Textende) wird
    geschwaerzt - z. B. ein Token, von dem nur der Anfang stehen blieb. -> (Text, Anzahl)."""
    if not s:
        return s or "", 0
    n = 0
    teile = s.split("\n" + SCHNITT)
    for i, t in enumerate(teile):
        if i < len(teile) - 1 or ende:
            m = _SCHNITT_TOKEN.search(t)
            if m and len(m.group(0)) >= 4:
                teile[i] = t[:m.start()] + _marke("schnitt")
                n += 1
                continue
            m = _SCHNITT_WERT.search(t)
            v = m.group(m.re.groups) if m else None
            if m and v and not _ist_platzhalter(v) and not v.startswith("[GEHEIM:"):
                teile[i] = t[:m.start(m.re.groups)] + _marke("schnitt")
                n += 1
    return ("\n" + SCHNITT).join(teile), n
# Werte, die keine Geheimnisse sind (Platzhalter, Variablen, Zaehler wie "tokens: 1234")
_PLATZHALTER = _re.compile(r"^(?:\*+|x{3,}|\.{3}|…|<[^>]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|%\(?[A-Za-z_]*\)?s?|null|none|nil|true|"
                           r"false|yes|no|ja|nein|undefined|redacted|\[geheim:[a-z]+\]|changeme|\d{1,6})$", _I)
_ZAEHLER = _re.compile(r"tokens?\W*$|_tokens$|^max_tokens|count|anzahl|_ms$|_len$", _I)
_ENV_ZEILE = _re.compile(r"^[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*[\"']?([^\s\"']*)[\"']?[ \t]*$", _re.M)
_KANDIDAT = _re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{32,}(?![A-Za-z0-9+/=_-])")
_HEX = _re.compile(r"^[0-9a-fA-F]+$")
_HASH_VOR = _re.compile(r"(?:sha(?:1|224|256|384|512)|md5|digest|hash|commit|checksum|prüfsumme|pruefsumme|etag|oid)\W{0,3}$", _I)
_UNSICHTBAR = _re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_DATEN = _re.compile(r"data:[a-z]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", _I)
# Werkzeugaufrufe, deren AUSGABE ganz ersetzt wird (Dateien mit Zugangsdaten, Schluesselbund, Umgebung)
SENSIBLE_DATEI = _re.compile(r"(?:^|[\s/\"'=])(?:\.env(?:\.[\w.-]+)?|[\w.-]*\.(?:pem|key|p12|pfx|jks|keystore|kdbx)|id_(?:rsa|dsa|ecdsa|"
                             r"ed25519)(?!\.pub)|[\w.-]*credentials[\w.-]*|[\w.-]*secrets?(?:\.[\w]+)?|\.netrc|\.pgpass|\.npmrc|"
                             r"\.pypirc|\.git-credentials|kubeconfig|\.kube/config|hooks\.json|htpasswd|shadow|token)"
                             r"(?=$|[\s\"';|&)])", _I)
SENSIBLE_BEFEHL = _re.compile(r"\bsecurity\s+find-(?:generic|internet)-password\b[^\n]*\s-[a-zA-Z]*w|\bprintenv\b|"
                              r"(?:^|[;&|]\s*)env\s*(?:$|[;&|])|\bset\s*$|\bdeclare\s+-x\b|\bexport\s+-p\b|"
                              r"\bgpg2?\b[^\n]*(?:--export-secret|\s--decrypt\b|\s-[a-zA-Z]*d\b)|"
                              r"(?:^|[;&|(]\s*|\bsudo\s+)(?:pass|gopass)\s+(?!(?:ls|list|find|search|grep|init|insert|generate|rm|mv|cp|git|"
                              r"edit|help|version|--help|-h)\b)\S|\bgopass\s+show\b|\bpass\s+show\b|"
                              r"\bbw\s+(?:get|unlock|export)\b|\brbw\s+(?:get|unlock)\b|\bsecret-tool\s+lookup\b|/run/secrets/|"
                              r"\bop\s+(?:read|item\s+get)\b|\bvault\s+(?:kv\s+get|read)\b|\bkubectl\b[^\n]*\bsecrets?\b|"
                              r"\bage\b[^\n]*\s(?:-d|--decrypt)\b|\bsops\b[^\n]*\s(?:-d|--decrypt|exec-env)\b|"
                              r"\bdocker\s+(?:secret|exec\b[^\n]*\benv\b)|\bsystemd-creds\s+(?:cat|decrypt)\b", _I | _re.M)
SCHREIBEN = ("Write", "Edit", "MultiEdit", "NotebookEdit")    # Werkzeuge, die eine Datei schreiben (Eingabe = Inhalt)


def sensibel_schreiben(name, pfad):
    """Schreibt ein Werkzeugaufruf in eine sensible Datei (.netrc, .env, Schluessel ...)? Dann wird die Eingabe ganz ersetzt."""
    return name in SCHREIBEN and bool(pfad) and bool(SENSIBLE_DATEI.search(pfad.split("\n", 1)[0]))


def entropie(s):
    """Shannon-Entropie je Zeichen (Bit)."""
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * _math.log2(c / n) for c in (s.count(x) for x in set(s)))


def _klassen(s):
    return sum((any(c.islower() for c in s), any(c.isupper() for c in s), any(c.isdigit() for c in s)))


def _ist_platzhalter(v):
    return not v or bool(_PLATZHALTER.match(v.strip()))


def _zufaellig(v, mindest=16):
    """Sieht ein Wert nach Zufallsschluessel aus (lang, gemischt, hohe Entropie)?"""
    return len(v) >= mindest and _klassen(v) >= 2 and entropie(v) >= 3.5


def sensible_quelle(eingabe):
    """Werkzeug-Eingabe (Befehl, Pfad) -> True, wenn die Ausgabe ganz ersetzt werden muss."""
    return bool(eingabe) and bool(SENSIBLE_DATEI.search(eingabe) or SENSIBLE_BEFEHL.search(eingabe))


def _varianten(v):
    out = {v, _quote(v, safe=""), _quote_plus(v)}
    try:
        out.add(_b64.b64encode(v.encode()).decode().rstrip("="))
    except Exception:  # noqa: BLE001
        pass
    return [x for x in out if len(x) >= BEKANNT_MIN]


def schwaerzen(text, bekannte=()):
    """text -> (geschwaerzter Text, Anzahl Schwaerzungen). bekannte = Werte, die der Server kennt (nur Server)."""
    if not text:
        return text or "", 0
    n = [0]

    def ers(art):
        def f(m):
            n[0] += 1
            return _marke(art)
        return f

    def ers2(art):
        def f(m):
            v = m.group(2)
            if _ist_platzhalter(v) or v.startswith("[GEHEIM:") or v.casefold().rstrip(".!?:") in _KEIN_WERT:
                return m.group(0)
            n[0] += 1
            return m.group(1) + _marke(art)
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
    # 4. Kopfzeilen, Adressen, Befehlszeilen
    for (art, rx), w in zip(KOEPFE, _TORE_KOEPFE):
        if tor(w):
            text = rx.sub(ers2(art), text)

    def url_tok(m):
        v = m.group(2)
        if not (_zufaellig(v, 16) or _SCHNITT_TOKEN.match(v)) or v.startswith("[GEHEIM:"):
            return m.group(0)
        n[0] += 1
        return m.group(1) + _marke("url")
    if "://" in low:
        text = URL_TOKEN.sub(url_tok, text)

    # 5. Zuweisungen mit verdaechtigem Namen (KEY=wert, "key": "wert", export KEY=...) - Zaehler wie "tokens: 12" bleiben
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
        if _ist_platzhalter(v) or v.startswith("[GEHEIM:") or (_ZAEHLER.search(k.rstrip("\"': =\t")) and v.isdigit()):
            return m.group(0)
        n[0] += 1
        return k + vor + _marke("wert")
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
            text = "".join(rx.sub(zuw_haupt, t_) if ok_ else t_ for ok_, t_ in teile)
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
        if _HEX.match(v):
            if len(v) < 48 or _HASH_VOR.search(vor):
                return v
        elif v.startswith("/") or "//" in v or _klassen(v) < 3 or entropie(v) < 4.0:
            return v
        n[0] += 1
        return _marke("entropie")
    text_ = text
    text = _KANDIDAT.sub(rest, text)
    return text, n[0]
# --- GEHEIM-ENDE ---


# --- Nur Server: bekannte Werte ------------------------------------------------------------------------------------------
_cache = {}
_lock = threading.Lock()
CACHE_S = 60.0


def _env_werte():
    import re
    rx = re.compile(r"(?:SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|PRIVATE|CREDENTIAL)", re.I)
    out = [v for k, v in os.environ.items() if rx.search(k) and isinstance(v, str)]
    url = os.environ.get("DATABASE_URL") or ""
    try:
        pw = urlparse(url).password
        if pw:
            out.append(pw)
    except ValueError:
        pass
    return out


def _server_werte():
    out = _env_werte()
    try:
        import auth
        st = auth.settings()
        for sec, f in auth.SECRET_FIELDS:
            v = (st.get(sec) or {}).get(f)
            if isinstance(v, str):
                out.append(v)
        out.append(auth.SECRET)
    except Exception as ex:  # noqa: BLE001 - nie am Filter scheitern (die Muster laufen trotzdem)
        print(f"archiv: bekannte Werte (Server) nicht lesbar: {type(ex).__name__}", flush=True)
    return out


def _konto_werte(uid):
    """Eigene Zugangsdaten des Kontos (entschluesselt, nur im Speicher)."""
    from db import connect as _db
    out = []
    with _db() as c:
        def rows(sql):
            try:
                return c.execute(sql, (uid,)).fetchall()
            except Exception:  # noqa: BLE001 - Tabelle fehlt (aeltere Datenbank)
                return []
        from saga.calendars import _cal_fernet
        cf = _cal_fernet()
        enc = [(cf, r[0]) for r in rows("SELECT secret FROM immich_key WHERE uid=?")]
        enc += [(cf, r[0]) for r in rows("SELECT secret FROM cal_account WHERE uid=?")]
        enc += [(cf, r[0]) for r in rows("SELECT secret FROM bookorbit_link WHERE uid=? AND secret IS NOT NULL")]
        try:
            from saga import nextcloud
            enc += [(nextcloud._fernet(), r[0]) for r in rows("SELECT secret FROM nc_account WHERE uid=?")]
        except Exception:  # noqa: BLE001
            pass
        try:
            from saga import raum_ha
            enc += [(raum_ha._fernet(), r[0]) for r in rows("SELECT token_enc FROM user_ha WHERE uid=? AND token_enc <> ''")]
        except Exception:  # noqa: BLE001
            pass
    for f, s in enc:
        try:
            out.append(f.decrypt(s.encode()).decode())
        except Exception:  # noqa: BLE001 - anderer Schluessel, kaputter Wert: still uebergehen
            pass
    return out


def _ist_admin(uid):
    try:
        from db import connect as _db
        with _db() as c:
            r = c.execute("SELECT is_admin, disabled FROM users WHERE username=?", (uid,)).fetchone()   # username = uid
        return bool(r and r[0] and not r[1])
    except Exception:  # noqa: BLE001 - im Zweifel kein Admin (dann nur die eigenen Werte)
        return False


def bekannte_werte(uid, now=None):
    """Bekannte Geheimnisse fuer das Konto, CACHE_S zwischengespeichert, nur im Speicher: die eigenen Zugangsdaten des
    Kontos; die des Servers (LDAP-Bind, Backup, OIDC, Umgebung, Datenbank ...) NUR fuer Admin-Konten. Sonst waere das
    Archiv ein Orakel: ein Konto laedt einen geratenen Wert hoch und sieht an [GEHEIM:bekannt] bzw. geschwaerzt, dass er
    stimmt."""
    now = now or time.time()
    with _lock:
        hit = _cache.get(uid)
        if hit and now - hit[0] < CACHE_S:
            return hit[1]
    werte = _server_werte() if _ist_admin(uid) else []
    try:
        werte = werte + _konto_werte(uid)
    except Exception as ex:  # noqa: BLE001
        print(f"archiv: bekannte Werte (Konto) nicht lesbar: {type(ex).__name__}", flush=True)
    werte = tuple(sorted({v for v in werte if isinstance(v, str) and len(v) >= BEKANNT_MIN}))
    with _lock:
        _cache[uid] = (now, werte)
        if len(_cache) > 256:
            _cache.pop(next(iter(_cache)))
    return werte


def vergessen(uid=None):
    with _lock:
        if uid is None:
            _cache.clear()
        else:
            _cache.pop(uid, None)
