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
BATCH_BYTES = 1_500_000              # unter REQUEST_MAX (2 MB) des Servers
BATCH_PAARE = 200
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

GEHEIM_VERSION = 1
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
)
# Kopfzeilen und Befehlszeilen: Gruppe 1 bleibt stehen, Gruppe 2 wird ersetzt
KOEPFE = (
    ("header", _re.compile(r"((?:proxy-)?authorization\s*[:=]\s*[\"']?(?:(?:bearer|basic|token|bot|digest|apikey)\s+)?)"
                           r"([^\s\"',;]+)", _I)),
    ("header", _re.compile(r"(\bbearer\s+)([A-Za-z0-9._~+/=-]{12,})", _I)),
    ("header", _re.compile(r"((?:set-)?cookie\s*:\s*)([^\n\"']+)", _I)),
    ("header", _re.compile(r"(x-(?:api|auth|access)-(?:key|token)\s*[:=]\s*[\"']?)([^\s\"']+)", _I)),
    ("wert", _re.compile(r"((?:\s-u|--user)\s+[\"']?[^\s:\"'@]+:)([^\s\"']+)")),
    ("url", _re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>]{1,200}:)([^\s@/\"'<>]+)(?=@)", _I)),
    ("url", _re.compile(r"([?&](?:access_token|refresh_token|id_token|token|api_key|apikey|key|secret|client_secret|password|"
                        r"passwd|pwd|sig|signature|auth)=)([^&\s\"'#]+)", _I)),
    ("wert", _re.compile(r"(--(?:password|passwd|pass|token|secret|api-key|apikey|auth-token|access-token)(?:=|\s+))"
                         r"([^\s-][^\s]*)", _I)),
    ("wert", _re.compile(r"(\bsshpass\s+-p\s*)(\S+)")),
    ("wert", _re.compile(r"(\bmysql(?:dump)?\b[^\n]*?\s-p)([^\s-]\S*)")),
)
# Name einer Zuweisung, deren Wert geschwaerzt wird (author/authority sind keine Geheimnisse)
NAME = (r"[A-Za-z0-9_.-]{0,40}(?:passw(?:or)?d|passwort|kennwort|passphrase|\bpass\b|pwd|secret|geheim|token|api[_-]?key|apikey|"
        r"private[_-]?key|credential|auth(?!or)|cookie|session[_-]?(?:id|key|secret)|salt|dsn|conn(?:ection)?[_-]?str(?:ing)?)"
        r"[A-Za-z0-9_.-]{0,40}")   # Laenge begrenzt: kein Rueckverfolgen ueber lange Bezeichner
ZUWEISUNGEN = (
    ("wert", _re.compile(r"(\"" + NAME + r"\"\s*:\s*\")((?:[^\"\\\n]|\\.){1,4000})(?=\")", _I)),
    ("wert", _re.compile(r"('" + NAME + r"'\s*:\s*')([^'\n]{1,4000})(?=')", _I)),
    ("wert", _re.compile(r"((?:^|(?<=[\s;,{(]))(?:export\s+)?" + NAME + r"\s*(?:=|:(?!//))[ \t]*[\"']?)([^\s\"',;]+)", _I | _re.M)),
)
# Werte, die keine Geheimnisse sind (Platzhalter, Variablen, Zaehler wie "tokens: 1234")
_PLATZHALTER = _re.compile(r"^(?:\*+|x{3,}|\.{3}|…|<[^>]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|%\(?[A-Za-z_]*\)?s?|null|none|nil|true|"
                           r"false|yes|no|ja|nein|undefined|redacted|\[geheim:[a-z]+\]|changeme|\d{1,6})$", _I)
_ZAEHLER = _re.compile(r"tokens?\W*$|_tokens$|^max_tokens|count|anzahl|_ms$|_len$", _I)
_ENV_ZEILE = _re.compile(r"^[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*[\"']?([^\s\"']*)[\"']?[ \t]*$", _re.M)
_KANDIDAT = _re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{32,}(?![A-Za-z0-9+/=_-])")
_HEX = _re.compile(r"^[0-9a-fA-F]+$")
_HASH_VOR = _re.compile(r"(?:sha(?:1|224|256|384|512)|md5|digest|hash|commit|checksum|prüfsumme|pruefsumme|etag|oid)\W{0,3}$", _I)
_DATEN = _re.compile(r"data:[a-z]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", _I)
# Werkzeugaufrufe, deren AUSGABE ganz ersetzt wird (Dateien mit Zugangsdaten, Schluesselbund, Umgebung)
SENSIBLE_DATEI = _re.compile(r"(?:^|[\s/\"'=])(?:\.env(?:\.[\w.-]+)?|[\w.-]*\.(?:pem|key|p12|pfx|jks|keystore|kdbx)|id_(?:rsa|dsa|ecdsa|"
                             r"ed25519)(?!\.pub)|[\w.-]*credentials[\w.-]*|[\w.-]*secrets?(?:\.[\w]+)?|\.netrc|\.pgpass|\.npmrc|"
                             r"\.pypirc|\.git-credentials|kubeconfig|\.kube/config|hooks\.json|htpasswd|shadow|token)"
                             r"(?=$|[\s\"';|&)])", _I)
SENSIBLE_BEFEHL = _re.compile(r"\bsecurity\s+find-(?:generic|internet)-password\b[^\n]*\s-w\b|\bprintenv\b|(?:^|[;&|]\s*)env\s*(?:$|[;&|])|"
                              r"\bset\s*$|\bdeclare\s+-x\b|\bexport\s+-p\b|\bgpg\b[^\n]*--export-secret|\bpass\s+show\b|"
                              r"\bop\s+(?:read|item\s+get)\b|\bvault\s+(?:kv\s+get|read)\b|\bkubectl\b[^\n]*\bsecrets?\b", _I | _re.M)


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
            if _ist_platzhalter(v) or v.startswith("[GEHEIM:"):
                return m.group(0)
            n[0] += 1
            return m.group(1) + _marke(art)
        return f

    text = _DATEN.sub("[Daten]", text)
    # 1. bekannte Werte (laengste zuerst, damit ein Teilwert keinen laengeren zerreisst)
    for v in sorted({x for b in bekannte if isinstance(b, str) and len(b) >= BEKANNT_MIN for x in _varianten(b)}, key=len,
                    reverse=True):
        k = text.count(v)
        if k:
            n[0] += k
            text = text.replace(v, _marke("bekannt"))
    # 2. Bloecke, 3. Tokens mit Praefix
    for art, rx in BLOECKE + TOKENS:
        text = rx.sub(ers(art), text)
    # 4. Kopfzeilen, Adressen, Befehlszeilen
    for art, rx in KOEPFE:
        text = rx.sub(ers2(art), text)

    # 5. Zuweisungen mit verdaechtigem Namen (KEY=wert, "key": "wert", export KEY=...) - Zaehler wie "tokens: 12" bleiben
    def zuw(m):
        name = m.group(1)
        v = m.group(2)
        if _ist_platzhalter(v) or v.startswith("[GEHEIM:") or (_ZAEHLER.search(name.rstrip("\"': =\t")) and v.isdigit()):
            return m.group(0)
        n[0] += 1
        return m.group(1) + _marke("wert")
    for _art, rx in ZUWEISUNGEN:
        text = rx.sub(zuw, text)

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
        weg = [m for f in teile if len(f) >= 3 for m in f if _zufaellig(m.group(2), 12) and not m.group(2).startswith("[GEHEIM:")]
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


def werkzeug_text(name, inp):
    """Eingabe eines Werkzeugaufrufs als kurzer Text."""
    if not isinstance(inp, dict):
        return str(inp)[:500]
    g = inp.get
    if name == "Bash":
        return str(g("command") or "")[:1000]
    if name in ("Read", "NotebookRead"):
        return str(g("file_path") or g("notebook_path") or "") + (f" (ab {g('offset')})" if g("offset") else "")
    if name == "Edit":
        return f"{g('file_path') or ''}\n- {str(g('old_string') or '')[:600]}\n+ {str(g('new_string') or '')[:600]}"
    if name == "MultiEdit":
        return f"{g('file_path') or ''} ({len(g('edits') or [])} Änderungen)"
    if name == "Write":
        return f"{g('file_path') or ''}\n" + "\n".join(str(g("content") or "").splitlines()[:10])
    if name in ("Grep", "Glob"):
        return f"{g('pattern') or ''} {g('path') or ''}".strip()
    if name in ("Agent", "Task"):
        return f"{g('description') or ''}\n{str(g('prompt') or '')[:800]}".strip()
    if name == "WebFetch":
        return str(g("url") or "")
    if name == "WebSearch":
        return str(g("query") or "")
    return json.dumps(inp, ensure_ascii=False)[:500]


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


def zerlegen(zeilen):
    """JSONL-Zeilen einer Sitzung -> (meta, paare). paare = [{"nr", "zeit", "bloecke": [{"art", "name"?, "text"}]}].
    Geschwaerzt (ohne bekannte Werte) und vorgekuerzt; meta = {"sitzung", "cwd", "zweig", "geschwaerzt"}."""
    meta = {"sitzung": None, "cwd": None, "zweig": "", "geschwaerzt": 0}
    paare, cur, werkzeuge = [], None, {}

    def neu(zeit):
        nonlocal cur
        cur = {"nr": len(paare), "zeit": zeit, "bloecke": []}
        paare.append(cur)

    def add(art, text, name=None, zeit=None):
        if cur is None:
            neu(zeit or 0.0)
        if not text:
            return
        t_, n = schwaerzen(text)
        meta["geschwaerzt"] += n
        b = {"art": art, "text": kopf_ende(t_, VOR[art])}
        if name:
            b["name"] = name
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
                    name, eing = werkzeuge.get(b.get("tool_use_id"), (None, ""))
                    if ist_echo(name):
                        add("ergebnis", ECHO_TEXT, zeit=zeit)
                    elif sensible_quelle(eing):
                        meta["geschwaerzt"] += 1
                        add("ergebnis", "[GEHEIM:datei]", zeit=zeit)
                    else:
                        s = _ergebnis_text(b.get("content"))
                        add("ergebnis", ("Fehler: " if b.get("is_error") else "") + s if s else "", zeit=zeit)
        else:
            for b in c if isinstance(c, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    add("text", str(b.get("text") or "").strip(), zeit=zeit)
                elif b.get("type") == "tool_use":
                    name = str(b.get("name") or "?")[:100]
                    eing = werkzeug_text(name, b.get("input"))
                    werkzeuge[b.get("id")] = (name, eing)
                    add("werkzeug", eing or "-", name=name, zeit=zeit)
                # thinking/redacted_thinking: nicht im Archiv
    paare = [p for p in paare if p["bloecke"]]
    for p in paare:
        p["zeit"] = p["zeit"] or 0.0
    return meta, paare


def stapel(paare):
    """Paare in Anfragen unter BATCH_BYTES / BATCH_PAARE teilen."""
    out, cur, size = [], [], 0
    for p in paare:
        n = len(json.dumps(p, ensure_ascii=False).encode())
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
    rq = urllib.request.Request(url.rstrip("/") + "/api/v1/memory/archiv", data=json.dumps(body).encode(), method="POST",
                                headers={"Authorization": "Bearer " + tok, "Accept": "application/json",
                                         "Content-Type": "application/json", "User-Agent": CLIENT})
    opener = urllib.request.build_opener(saga_hooks._NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(rq, timeout=timeout) as r:
        return json.loads(r.read(1024 * 1024) or b"{}")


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
    antworten = [sender(dict(body0, paare=teil)) for teil in stapel(neu)]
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
    try:
        z = datei(p)
        log(f"hook: {z.get('paare', 0)} Paare, {z.get('geschwaerzt', 0)} geschwaerzt")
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
