"""Raumdisplay: KI-Kontingent je Konto und eigener Anthropic-Schluessel (Bugs-DB 2963, Plan "Raumdisplay Stufe 1"
Abschnitt 1.7). Gilt einmal je Konto, nicht je Display.

Eigener Schluessel (nur schreibbar): user_kv k=KV, v = JSON {enc, am, fehler, fehler_am} - ohne Migration.
  enc        Fernet-Token (eigene Ableitung FERNET_SALT + SECRET_KEY, wie die Kalender- und Einstellungs-Geheimnisse);
             der Klartext steht nie in der Datenbank, nie in einer Antwort, nie im Log
  am         gesetzt um (Sekunden seit 1970) - einzige Anzeige neben "gesetzt"
  fehler     null | "anmeldung" (401/403 der API) | "schluessel" (Schluessel ohne Workspace, wie 3017) | "abrechnung" (402 bzw.
             Ausgabengrenze, 3032) - zuletzt beim
             Benutzen gesehen; ein erfolgreicher Aufruf loescht ihn. Geschrieben nur, solange derselbe Schluessel
             gespeichert ist (Vergleich auf den ganzen gespeicherten Wert): ein spaeter Fehler des alten Schluessels
             markiert nie den neuen.
Mit eigenem Schluessel entfaellt Sagas Kontingent (Tag und Monats-Notbremse); gezaehlt wird nur zur Anzeige im Pool
POOL_EIGEN. Das Rate-Limit je Display (raum_ki._bremse) bleibt. Ein kaputter eigener Schluessel faellt NIE auf Sagas
Schluessel zurueck (raum_ki: 502 raum_ki_fehler mit quelle "eigen"). Konto loeschen nimmt user_kv mit (USER_TABLES);
das persoenliche Backup (userbackup.KV_KEYS) und der Datenexport enthalten den Eintrag nicht.

Schluesseltyp (Bugs-DB 3076): erwartet wird PRAEFIX_API ("sk-ant-api03-"). Admin-Schluessel ("sk-ant-admin...") und
OAuth-Tokens ("sk-ant-oat...", z. B. aus einem Claude-Abo) koennen nie Anfragen an die Messages-API stellen -> 400
raum_schluessel_falscher_typ, nichts gespeichert. Jedes andere Praefix wird gespeichert, die Antwort traegt aber
warnung "praefix_unbekannt": Anthropic fuehrt neue Praefixe ein (api03 ist schon die dritte Fassung), ein hartes Nein
wuerde gueltige neue Schluessel bis zu einem Saga-Update aussperren; ob der Schluessel gilt, zeigt ohnehin der erste
Aufruf (fehler "anmeldung"). Weder Antwort noch Meldung noch Log enthalten den Schluessel oder einen Teil davon.

Einmaliger Hinweis "praxis" (3076, wie die HA-Hinweise in raum_ha): eigener Workspace nur fuer die Raumdisplays mit
monatlichem Ausgabelimit, Schluessel nicht wiederverwenden, zum Testen ein eigener Test-Schluessel. Quittung je Konto in
user_kv k=KV_HINWEISE, v = JSON {"praxis": ts}; bleibt beim Loeschen oder Ersetzen des Schluessels (der Rat haengt nicht
an einem bestimmten Schluessel). Angezeigt, solange nicht quittiert und das Konto einen Schluessel eintragen darf oder
einen hat.

Besitzer (Sitzung + X-Saga):
  GET    /api/settings/raum/ki             -> {schluessel: {gesetzt, am, fehler, fehler_am}, verbrauch: {...}, darf,
                                               hinweise: {praxis}}
  PUT    /api/settings/raum/ki/schluessel  {api_key} -> wie GET, bei unbekanntem Praefix dazu warnung, warnung_hinweis
                                               (nur mit darf_koppeln, sonst 403)
  DELETE /api/settings/raum/ki/schluessel  -> wie GET (immer erlaubt)
  POST   /api/settings/raum/ki/hinweis     {art: "praxis"} -> wie GET (Hinweis verstanden)"""
import base64
import hashlib
import json
import re
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import ai_units, raum
from saga.core import SECRET, _api_guard, _bad, _body, _json_load, t

router = APIRouter()

KV = "raum.ki_schluessel"
KV_HINWEISE = "raum.ki_hinweise"            # 3076: {"praxis": ts} - einmaliger Hinweis verstanden
HINWEISE = ("praxis",)
PRAEFIX_API = "sk-ant-api03-"               # 3076: erwarteter Schluesseltyp (Messages-API)
FALSCHE_TYPEN = (("sk-ant-admin", "admin"), ("sk-ant-oat", "oauth"))
FERNET_SALT = "hk-raum-ki|"
POOL = "raum"                               # Sagas Schluessel (Kontingent, Notbremse) - wie raum_ki.POOL
POOL_ZUSCHLAG = "raum_zuschlag"                 # 3260: Preis-Zuschlag teurer Modelle (real_in/real_out), zaehlt nur zur Notbremse
POOL_EIGEN = "raum_eigen"                   # eigener Schluessel: nur gezaehlt (Anzeige), nie begrenzt
FEHLER = ("anmeldung", "schluessel", "abrechnung")
_KEY_RE = re.compile(r"^[\x21-\x7e]{20,300}$")      # druckbares ASCII ohne Leerzeichen
_NO_STORE = {"Cache-Control": "no-store"}


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256((FERNET_SALT + SECRET).encode()).digest()))


def _roh(c, uid):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, KV)).fetchone()
    return r[0] if r else None


def _eintrag(roh):
    d = _json_load(roh, {}) if roh else {}
    return d if isinstance(d.get("enc"), str) else None


def lesen(uid):
    """-> (zustand, schluessel, roh): zustand "keiner" | "ok" | "unlesbar" (z. B. SECRET_KEY gewechselt). roh = der
    gespeicherte Wert (fuer fehler_merken); schluessel nur bei "ok"."""
    with _db() as c:
        roh = _roh(c, uid)
    d = _eintrag(roh)
    if d is None:
        return ("keiner", "", None) if roh is None else ("unlesbar", "", roh)
    try:
        return "ok", _fernet().decrypt(d["enc"].encode()).decode(), roh
    except Exception:  # noqa: BLE001 - Schluessel gewechselt / beschaedigt; nie den Wert ausgeben
        return "unlesbar", "", roh


def setzen(uid, key):
    v = json.dumps({"enc": _fernet().encrypt(key.encode()).decode(), "am": time.time(), "fehler": None, "fehler_am": None})
    with _db() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, KV, v))


def loeschen(uid):
    with _db() as c, c:
        return c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (uid, KV)).rowcount > 0


def fehler_merken(uid, roh, grund):
    """Fehler des eigenen Schluessels merken (grund in FEHLER) bzw. loeschen (None) - nur, wenn noch genau dieser Wert
    gespeichert ist und sich etwas aendert (ein erfolgreicher Aufruf schreibt sonst nichts)."""
    d = _eintrag(roh)
    if d is None or d.get("fehler") == grund:
        return
    d = dict(d, fehler=grund, fehler_am=time.time() if grund else None)
    with _db() as c, c:
        c.execute("UPDATE user_kv SET v=? WHERE uid=? AND k=? AND v=?", (json.dumps(d), uid, KV, roh))


def _monat_beginn(day):
    return day[:8] + "01"


def monat_tokens(c, beginn):
    """Tokens der Monats-Notbremse (ganzer Server, seit beginn): echte Tokens im Pool "raum" plus Preis-Zuschlag teurerer
    Modelle (Pool "raum_zuschlag", Opus zaehlt z. B. ein Vielfaches des Standardmodells)."""
    n = c.execute("SELECT COALESCE(SUM(real_in + real_out), 0) FROM ai_units WHERE pool IN (?, ?) AND day>=?",
                  (POOL, POOL_ZUSCHLAG, beginn)).fetchone()[0]
    return int(n or 0)


def verbrauch(uid, cfg=None):
    """Zahlen dieses Kalendermonats (nur Zahlen): saga/eigen je {anfragen, tokens_ein, tokens_aus}, heute = Anfragen
    heute ueber Sagas Schluessel, grenze_tag (0 = unbegrenzt), monat_voll = Monats-Notbremse des Servers erreicht."""
    cfg = raum.cfg() if cfg is None else cfg
    day = ai_units.today()
    m = _monat_beginn(day)
    out = {"monat": day[:7], "saga": {"anfragen": 0, "tokens_ein": 0, "tokens_aus": 0},
           "eigen": {"anfragen": 0, "tokens_ein": 0, "tokens_aus": 0}, "heute": 0,
           "grenze_tag": max(0, int(cfg.get("quota_day") or 0)), "monat_voll": False}
    with _db() as c:
        for pool, u, ri, ro in c.execute("SELECT pool, COALESCE(SUM(units), 0), COALESCE(SUM(real_in), 0), COALESCE(SUM(real_out), 0) "
                                         "FROM ai_units WHERE uid=? AND pool IN (?, ?) AND day>=? GROUP BY pool",
                                         (uid, POOL, POOL_EIGEN, m)).fetchall():
            out["saga" if pool == POOL else "eigen"] = {"anfragen": int(u), "tokens_ein": int(ri), "tokens_aus": int(ro)}
        r = c.execute("SELECT units FROM ai_units WHERE uid=? AND day=? AND pool=?", (uid, day, POOL)).fetchone()
        out["heute"] = int(r[0]) if r else 0
        lim = int(cfg.get("quota_month_tokens") or 0)
        if lim > 0:
            out["monat_voll"] = monat_tokens(c, m) >= lim
    return out


def eigen_zaehlen(uid, usage=None, anfrage=False):
    """Eigener Schluessel: Anfrage (+1) bzw. Tokens laut API im Pool POOL_EIGEN zaehlen - nur Anzeige."""
    def n(k):
        v = getattr(usage, k, 0) if usage is not None else 0
        return int(v or 0)
    rin = n("input_tokens") + n("cache_creation_input_tokens") + n("cache_read_input_tokens")
    rout = n("output_tokens")
    if not anfrage and not rin and not rout:
        return
    day = ai_units.today()
    with _db() as c, c:
        ai_units._ensure(c, uid, day, POOL_EIGEN)
        c.execute("UPDATE ai_units SET units = units + ?, real_in = real_in + ?, real_out = real_out + ? WHERE uid=? AND day=? AND pool=?",
                  (1 if anfrage else 0, rin, rout, uid, day, POOL_EIGEN))


def typ(key):
    """-> None (erwarteter Typ), "admin" | "oauth" (falscher Typ, wird abgelehnt) oder "unbekannt" (gespeichert mit
    Warnung). Gibt nie einen Teil des Schluessels zurueck."""
    if key.startswith(PRAEFIX_API):
        return None
    for p, art in FALSCHE_TYPEN:
        if key.startswith(p):
            return art
    return "unbekannt"


def _quittiert(c, uid):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, KV_HINWEISE)).fetchone()
    d = _json_load(r[0], {}) if r else {}
    return d if isinstance(d, dict) else {}


def hinweis_quittieren(uid, art):
    with _db() as c, c:
        d = dict(_quittiert(c, uid), **{art: time.time()})
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, KV_HINWEISE, json.dumps(d)))


def ansicht(uid):
    with _db() as c:
        d = _eintrag(_roh(c, uid))
        q = _quittiert(c, uid)
    s = {"gesetzt": False, "am": None, "fehler": None, "fehler_am": None}
    if d is not None:
        zustand = lesen(uid)[0]
        s = {"gesetzt": True, "am": d.get("am"), "fehler": "unlesbar" if zustand == "unlesbar" else
             (d.get("fehler") if d.get("fehler") in FEHLER else None), "fehler_am": d.get("fehler_am")}
    darf = raum.darf_koppeln(uid)
    return {"schluessel": s, "verbrauch": verbrauch(uid), "darf": darf,
            "hinweise": {"praxis": bool((darf or s["gesetzt"]) and not q.get("praxis"))}}


# --- Einstellungen des Besitzers (Sitzung + X-Saga) ----------------------------------------------------------------
@router.get("/api/settings/raum/ki")
def api_get(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse(ansicht(uid), headers=_NO_STORE)


@router.put("/api/settings/raum/ki/schluessel")
async def api_put(request: Request):
    """{api_key} - ersetzt einen vorhandenen Schluessel. Nur, wenn das Konto Raumdisplays nutzen darf."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not isinstance(b, dict) or set(b) != {"api_key"} or not isinstance(b["api_key"], str):
        return _bad(t("ungültige Anfrage"))
    key = b["api_key"].strip()
    if not _KEY_RE.match(key):
        return JSONResponse({"error": t("Das sieht nicht nach einem API-Schlüssel aus."), "code": "raum_schluessel_ungueltig"},
                            status_code=400, headers=_NO_STORE)
    art = typ(key)
    if art in ("admin", "oauth"):        # 3076: kann nie funktionieren -> nicht speichern (Text ohne Teile des Schluessels)
        txt = (t("Falscher Schlüsseltyp: Das ist ein Admin-Schlüssel. Er verwaltet die Anthropic-Organisation, kann aber keine Anfragen an Claude stellen. Lege in der Anthropic-Konsole einen API-Schlüssel an (beginnt mit sk-ant-api).")  # noqa: E501
               if art == "admin" else
               t("Falscher Schlüsseltyp: Das ist ein OAuth-Token (etwa aus einem Claude-Abo oder Claude Code), kein API-Schlüssel. Lege in der Anthropic-Konsole einen API-Schlüssel an (beginnt mit sk-ant-api)."))  # noqa: E501
        return JSONResponse({"error": txt, "code": "raum_schluessel_falscher_typ", "typ": art}, status_code=400, headers=_NO_STORE)
    if not await run_in_threadpool(raum.darf_koppeln, uid):
        return JSONResponse({"error": t("Raumdisplays sind für dein Konto nicht freigegeben."), "code": "raum_nicht_erlaubt"},
                            status_code=403, headers=_NO_STORE)
    await run_in_threadpool(setzen, uid, key)
    print(f"raum_konto: {uid} setzt eigenen Schluessel" + (" (unbekanntes Praefix)" if art else ""), flush=True)
    out = await run_in_threadpool(ansicht, uid)
    if art:                              # 3076: unbekanntes Praefix - gespeichert, nur Warnung (neue Praefixe moeglich)
        out.update(warnung="praefix_unbekannt",
                   warnung_hinweis=t("Gespeichert. Der Schlüssel hat aber nicht die übliche Form eines Anthropic-API-Schlüssels (sk-ant-api…). Antwortet der Sprachassistent nicht, prüfe ihn in der Anthropic-Konsole."))  # noqa: E501
    return JSONResponse(out, headers=_NO_STORE)


@router.post("/api/settings/raum/ki/hinweis")
async def api_hinweis(request: Request):
    """{art: "praxis"} - einmaligen Hinweis verstanden (3076, wie /api/settings/ha/hinweis). Ohne darf_koppeln erlaubt:
    die Quittung ist harmlos und wirkt nur auf die Anzeige."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not isinstance(b, dict) or set(b) != {"art"} or b["art"] not in HINWEISE:
        return _bad(t("ungültige Anfrage"))
    await run_in_threadpool(hinweis_quittieren, uid, b["art"])
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)


@router.delete("/api/settings/raum/ki/schluessel")
async def api_delete(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    if await run_in_threadpool(loeschen, uid):
        print(f"raum_konto: {uid} loescht eigenen Schluessel", flush=True)
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)
