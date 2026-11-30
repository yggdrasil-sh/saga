"""App-Version je Geraet (2881): welche Plattform und welche Version meldet die App bei der Anmeldung?

Gespeichert wird je Geraete-Anmeldung (device_login) NUR Plattform (ios, android, mac, windows, linux), App-Version und
der Zeitpunkt der letzten Meldung - nie der User-Agent, kein Geraetemodell, keine OS-Version, keine IP. Das ist eine
bewusste Ausnahme vom Grundsatz in saga/clientos.py (dort nur grobe Klassen, weil Versionen ein Fingerabdruck waeren):
Der Admin muss vor dem Einschalten von mfa_strict sehen, ob alle Geraete aktualisiert sind. Sichtbar nur im Admin-Bereich
(eigener Port), nie fuer normale Konten, nie ueber die Foederation. Die Angabe kommt vom Client und ist damit
faelschbar: sie dient nur der Anzeige, nie einer Zugriffsentscheidung.

Quellen: Kopf "X-Saga-App: <plattform>/<version>" (bevorzugt); ohne Kopf aus dem User-Agent, soweit der eine Version
traegt (Android "Saga-Android/<v>", Huelle "SagaApp/<v> (mac-shell|windows|linux)", Linux "Hlidskjalf-Linux/<v>").
iOS meldet im UA nur die Build-Nummer: die wird als "b<nr>" gespeichert und nie mit MIN_APP verglichen."""
import re
import time

from db import connect as _db
from saga import clientos

PLATFORMS = ("ios", "android", "mac", "windows", "linux")
THROTTLE = 3600          # je Geraet hoechstens einmal pro Stunde schreiben (ausser Plattform/Version aendern sich)
_CLASS_PLATFORM = {"ios-app": "ios", "android-app": "android", "mac-app": "mac", "windows-app": "windows", "linux-app": "linux"}
_VER = re.compile(r"[0-9][0-9A-Za-z.+-]{0,31}")
_UA_VER = re.compile(r"(?:Saga-Android|SagaApp|HlidskjalfApp|Hlidskjalf-Linux|Saga-Linux)/([0-9][0-9A-Za-z.+-]{0,31})", re.I)
_UA_IOS = re.compile(r"^[^/\s]+/(\d{1,9}) CFNetwork/")
_SEMVER = re.compile(r"\d+\.\d+")


def from_request(request):
    """(plattform, version) aus Kopf bzw. User-Agent; (None, None), wenn nichts Brauchbares da ist."""
    hd = str(request.headers.get("x-saga-app") or "")[:80].strip()
    plat, _, ver = hd.partition("/")
    plat, ver = plat.strip().lower(), ver.strip()
    if plat in PLATFORMS and _VER.fullmatch(ver):
        return plat, ver
    ua = str(request.headers.get("user-agent") or "")[:512]
    plat = _CLASS_PLATFORM.get(clientos.classify(ua))
    if not plat:
        return None, None
    m = _UA_VER.search(ua)
    if m:
        ver = m.group(1)
        if plat == "linux" and ver == "1.0":      # die alte Linux-App meldete fest 1.0 - keine echte Version
            ver = None
        return plat, ver
    m = _UA_IOS.match(ua) if plat == "ios" else None
    return plat, ("b" + m.group(1)) if m else None


def record(did, request):
    """Plattform/Version/Zeitpunkt am Geraet merken - gedrosselt: nur bei Aenderung oder wenn der letzte Eintrag aelter als
    eine Stunde ist (eine Anweisung, kein vorheriges Lesen). Fehler hier duerfen die Anmeldung nie stoeren."""
    plat, ver = from_request(request)
    if not plat or did is None:
        return
    now = time.time()
    try:
        with _db() as c, c:
            c.execute("UPDATE device_login SET app_platform=?, app_version=?, app_seen=? WHERE id=? AND "
                      "(app_seen IS NULL OR app_seen < ? OR app_platform IS DISTINCT FROM ? OR app_version IS DISTINCT FROM ?)",
                      (plat, ver, now, did, now - THROTTLE, plat, ver))
    except Exception as ex:  # noqa: BLE001
        print(f"appver: nicht gespeichert ({type(ex).__name__})", flush=True)


def is_old(version, floor):
    """Aelter als die Schwelle? Nur bei vergleichbaren Versionen (a.b[.c]); unbekannt/Build-Nummer -> False."""
    from version import newer
    if not floor or not version or not _SEMVER.match(str(version)):
        return False
    return newer(floor, version)


def overview(floor, active_days=30):
    """Fuer den Admin: Zeilen je Geraet (Konto, Name, Plattform, Version, letzter Kontakt) und eine Zusammenfassung.
    Letzter Kontakt = das spaetere von last_used (Anmeldung/Erneuerung) und app_seen. 'aktiv' = Kontakt in active_days Tagen."""
    with _db() as c:
        rows = c.execute("SELECT uid, name, app_platform, app_version, COALESCE(GREATEST(last_used, app_seen), last_used, app_seen, created)"
                         " FROM device_login ORDER BY 5 DESC, id DESC").fetchall()
    since = time.time() - active_days * 86400
    out, old_dev, old_acc, unk_dev = [], 0, set(), 0
    for uid, name, plat, ver, seen in rows:
        old = is_old(ver, floor)
        active = bool(seen and seen >= since)
        out.append({"uid": uid, "name": name, "platform": plat, "version": ver, "seen": seen, "old": old, "active": active})
        if active and old:
            old_dev += 1
            old_acc.add(uid)
        if active and not ver:
            unk_dev += 1
    return {"rows": out, "old_devices": old_dev, "old_accounts": len(old_acc), "unknown_devices": unk_dev,
            "active_days": active_days, "total": len(out)}
