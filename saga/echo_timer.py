"""Echo-Dots: Timer (Bugs-DB 3258, E5; Konzept 13.7).

Ein Display stellt Timer selbst (client_action). Ein Echo-Dot kennt nur die Timer-Ereignisse des ESPHome-Sprachclients
(VoiceAssistantTimerEventResponse: STARTED, UPDATED, CANCELLED, FINISHED) - die Zeit haelt Saga:
  echo_timer (Tabelle): id (t_ + Zufall), raum_device_id, uid, name, sekunden, ende (Unix-Zeit), status laeuft|fertig|abgebrochen.
  starten       aus der Antwort der KI bzw. des Schnellwegs (client_actions art timer) -> STARTED an den Dot.
  faellig       jede Sekunde (echo_sprache._tick): abgelaufene -> FINISHED (der Dot klingelt), status fertig.
  nach_verbindung  nach jedem (Neu-)Aufbau der Sprachverbindung: laufende noch einmal STARTED (Restzeit), in der Trennung
                abgelaufene (hoechstens NACHHOLEN_S alt) sofort FINISHED; aeltere still als fertig. FINISHED, die kurz vor
                dem Neuaufbau (hoechstens ZUSTELLUNG_S) auf eine vielleicht schon tote Verbindung gingen, noch einmal -
                "verbunden" heisst nicht "zugestellt" (Pruefung M3; lieber zweimal klingeln als gar nicht).
  stoppen/liste fuer die Werkzeuge timer_stopp / timer_liste der KI (nur Echo-Dots, raum_ki.TIMER).
Hoechstens MAX_JE_GERAET laufende Timer je Dot. Entkoppeln/Konto weg loescht die Timer (echo_geraete.loesen). Erledigte
Zeilen verschwinden nach einem Tag."""
import secrets
import threading
import time

from db import connect as _db
from saga import echo_proto as P

MAX_JE_GERAET = 3
MAX_S = 24 * 3600
NAME_MAX = 40
NACHHOLEN_S = 600
AUFRAEUMEN_S = 86400
ZUSTELLUNG_S = 75.0         # > echo_sprache.STILLE_S: so lange kann eine Verbindung tot sein, bevor Saga es merkt

_lock = threading.Lock()
_laufend = {}               # id -> {"did", "uid", "name", "sekunden", "ende"}
_gemeldet = {}              # id -> (x, monotonic): FINISHED gesendet, Zustellung unsicher
_S = {"geladen": False, "aufgeraeumt": 0.0}


def _laden():
    if _S["geladen"]:
        return
    with _db() as c:
        rows = c.execute("SELECT id, raum_device_id, uid, name, sekunden, ende FROM echo_timer WHERE status='laeuft'").fetchall()
    with _lock:
        _laufend.clear()
        for r in rows:
            _laufend[r[0]] = {"did": r[1], "uid": r[2], "name": r[3], "sekunden": r[4], "ende": r[5]}
        _S["geladen"] = True


def _ereignis(typ, tid, x, rest=None):
    gesamt = int(x["sekunden"])
    rest = gesamt if rest is None else max(0, int(rest))
    return "VoiceAssistantTimerEventResponse", {"event_type": typ, "timer_id": tid, "name": x["name"],
                                                 "total_seconds": gesamt, "seconds_left": rest,
                                                 "is_active": typ in (P.TIMER_STARTED, P.TIMER_UPDATED)}


def anzahl(did):
    _laden()
    with _lock:
        return sum(1 for x in _laufend.values() if x["did"] == did)


def aktiv(did):
    """3343: laeuft am Dot wirklich ein Timer (noch nicht abgelaufen)? Abgelaufene, die noch auf die Verbindung warten,
    zaehlen nicht - sonst fragt die KI nach einem Timer, den es nicht mehr gibt."""
    _laden()
    now = time.time()
    with _lock:
        return any(x["did"] == did and x["ende"] > now for x in _laufend.values())


def starten(dev, name, sekunden):
    """-> True (gestellt) | False (ungueltig oder schon MAX_JE_GERAET)."""
    from saga import echo_sprache
    if isinstance(sekunden, bool) or not isinstance(sekunden, int) or not 0 < sekunden <= MAX_S:
        return False
    name = " ".join(str(name or "").split())[:NAME_MAX]
    _laden()
    now = time.time()
    tid = "t_" + secrets.token_hex(6)
    x = {"did": dev["id"], "uid": dev["uid"], "name": name, "sekunden": sekunden, "ende": now + sekunden}
    with _lock:
        if sum(1 for y in _laufend.values() if y["did"] == dev["id"]) >= MAX_JE_GERAET:
            return False
        _laufend[tid] = x
    try:
        with _db() as c, c:
            c.execute("INSERT INTO echo_timer (id, raum_device_id, uid, name, sekunden, ende, status, angelegt) "
                      "VALUES (?,?,?,?,?,?,?,?)", (tid, dev["id"], dev["uid"], name, sekunden, x["ende"], "laeuft", now))
    except Exception:
        with _lock:
            _laufend.pop(tid, None)
        raise
    n, f = _ereignis(P.TIMER_STARTED, tid, x)
    echo_sprache.senden_an(dev["id"], n, **f)
    return True


def liste(did):
    """Laufende Timer des Dots -> [{name, sekunden, rest}] (frueheste zuerst)."""
    _laden()
    now = time.time()
    with _lock:
        xs = sorted((x for x in _laufend.values() if x["did"] == did and x["ende"] > now), key=lambda x: x["ende"])
        return [{"name": x["name"], "sekunden": x["sekunden"], "rest": max(0, int(x["ende"] - now))} for x in xs]


def stoppen(did, name=""):
    """Timer abbrechen: name leer = alle des Dots, sonst die mit genau diesem Namen (Gross/klein egal) -> Anzahl."""
    from saga import echo_sprache
    _laden()
    w = " ".join(str(name or "").split()).casefold()
    with _lock:
        ids = [k for k, x in _laufend.items() if x["did"] == did and (not w or x["name"].casefold() == w)]
        weg = {k: _laufend.pop(k) for k in ids}
    if not weg:
        return 0
    with _db() as c, c:
        for k in weg:
            c.execute("UPDATE echo_timer SET status='abgebrochen', gemeldet=? WHERE id=? AND status='laeuft'", (time.time(), k))
    now = time.time()
    for k, x in weg.items():
        n, f = _ereignis(P.TIMER_CANCELLED, k, x, x["ende"] - now)
        echo_sprache.senden_an(did, n, **f)
    return len(weg)


def faellig():
    """Abgelaufene Timer -> FINISHED an den Dot, status fertig. Nur, wenn der Dot verbunden ist; sonst holt
    nach_verbindung es nach. Raeumt _gemeldet (aelter als ZUSTELLUNG_S) jede Sekunde mit auf."""
    from saga import echo_sprache
    _laden()
    now, mono = time.time(), time.monotonic()
    with _lock:
        for k in [k for k, (_x, t) in _gemeldet.items() if mono - t > ZUSTELLUNG_S]:
            _gemeldet.pop(k, None)                     # sonst waechst es bei stabilen Verbindungen (nur nach_verbindung raeumte)
        ids = [k for k, x in _laufend.items() if x["ende"] <= now]
    for k in ids:
        with _lock:
            x = _laufend.get(k)
        if x is None:
            continue
        n, f = _ereignis(P.TIMER_FINISHED, k, x, 0)
        if not echo_sprache.senden_an(x["did"], n, **f):
            continue                                   # nicht verbunden: bleibt "laeuft", bis die Verbindung steht
        with _lock:
            _laufend.pop(k, None)
            _gemeldet[k] = (x, time.monotonic())
        with _db() as c, c:
            c.execute("UPDATE echo_timer SET status='fertig', gemeldet=? WHERE id=? AND status='laeuft'", (now, k))
    if now - _S["aufgeraeumt"] > 3600:
        _S["aufgeraeumt"] = now
        with _db() as c, c:
            c.execute("DELETE FROM echo_timer WHERE status <> 'laeuft' AND angelegt < ?", (now - AUFRAEUMEN_S,))


def nach_verbindung(did):
    """Nach dem Aufbau der Sprachverbindung -> [(nachricht, felder)]: laufende STARTED mit Restzeit, kuerzlich abgelaufene
    FINISHED; zu alte still als fertig."""
    _laden()
    now, mono = time.time(), time.monotonic()
    out, still = [], []
    with _lock:
        for k in [k for k, (x, t) in _gemeldet.items() if mono - t > ZUSTELLUNG_S]:
            _gemeldet.pop(k, None)
        for k in [k for k, (x, t) in _gemeldet.items() if x["did"] == did]:
            out.append(_ereignis(P.TIMER_FINISHED, k, _gemeldet.pop(k)[0], 0))
        for k, x in sorted(_laufend.items(), key=lambda kv: kv[1]["ende"]):
            if x["did"] != did:
                continue
            if x["ende"] > now:
                out.append(_ereignis(P.TIMER_STARTED, k, x, x["ende"] - now))
            elif now - x["ende"] <= NACHHOLEN_S:
                out.append(_ereignis(P.TIMER_FINISHED, k, x, 0))
                still.append(k)
            else:
                still.append(k)
        for k in still:
            _laufend.pop(k, None)
    if still:
        with _db() as c, c:
            for k in still:
                c.execute("UPDATE echo_timer SET status='fertig', gemeldet=? WHERE id=? AND status='laeuft'", (now, k))
    return out


def vergessen(did=None, uid=None):
    """Nach dem Loeschen der Zeilen (echo_geraete.loesen): Arbeitsspeicher nachziehen."""
    with _lock:
        for k in [k for k, x in _laufend.items() if (did is not None and x["did"] == did) or (uid is not None and x["uid"] == uid)]:
            _laufend.pop(k, None)
        for k in [k for k, (x, _t) in _gemeldet.items() if (did is not None and x["did"] == did) or (uid is not None and x["uid"] == uid)]:
            _gemeldet.pop(k, None)


def reset():
    """Tests: Arbeitsspeicher neu aus der Datenbank laden."""
    with _lock:
        _laufend.clear()
        _gemeldet.clear()
        _S["geladen"] = False


def _einhaengen():
    import sys
    from saga import raum_ki
    raum_ki.TIMER = sys.modules[__name__]


_einhaengen()
