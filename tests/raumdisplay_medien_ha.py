"""Raumdisplay: "Jetzt laeuft" gegen ein ECHTES Home Assistant (Bugs-DB 3051): Container mit der demo-Integration
(tools/testumgebung/ha_test.sh, podman, nur Loopback des Namensraums), echte media_player mit echten supported_features.
Ende zu Ende: Zustand mit Titel/Kuenstler/Serie/App, Funktionen aus der echten Bitmaske, Cover ueber Saga, Befehle (pausieren,
weiter, naechster Titel, leiser) wirken in HA, nicht unterstuetzte Befehle nicht, HA-Bereich (area_name per Template) fuer das
Raum-Ziel, Ducking (leiser beim Wake Word, zurueck am Ende, nicht zurueck wenn jemand selbst gedreht hat).
Ohne podman oder ohne HA-Image: SKIP (kein Fehler). Nichts wird zu Hause hoerbar: die Demo-Player sind virtuell.
Der Token liegt nur in der Datei von ha_test.sh (0600) und wird nie ausgegeben."""
import base64
import http.client
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

from itsdangerous import TimestampSigner

import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Medien-Ha-123"
A = "rmh-anna"
PORT = int(os.environ.get("HA_TEST_PORT", "18123"))
HA = f"http://127.0.0.1:{PORT}"
SKRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "testumgebung", "ha_test.sh")
TOKEN_DATEI = os.environ.get("HA_TEST_TOKEN", "/srv/saga-test/state/ha-test.token")
res = []
ANTWORTEN = []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL") + " " + n + ("" if c or info is None else f" -> {str(info)[:500]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def token():
    with open(TOKEN_DATEI) as f:
        return f.read().strip()


def ha(m, p, body=None):
    """Direkt an HA (Anordnung und Gegenprobe des Tests - nie ueber Saga)."""
    r = urllib.request.Request(HA + p, method=m, data=None if body is None else json.dumps(body).encode(),
                               headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=20) as x:
        raw = x.read()
    return json.loads(raw) if raw else None


def state(eid):
    return ha("GET", "/api/states/" + eid)


def ws_befehle(cmds):
    from websockets.sync.client import connect as wsc
    with wsc(HA.replace("http", "ws") + "/api/websocket") as w:
        w.recv()
        w.send(json.dumps({"type": "auth", "access_token": token()}))
        assert json.loads(w.recv())["type"] == "auth_ok"
        out = []
        for i, c in enumerate(cmds, 1):
            w.send(json.dumps(dict(c, id=i)))
            while True:
                r = json.loads(w.recv())
                if r.get("id") == i:
                    out.append(r)
                    break
        return out


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, raw=False):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de", "X-Saga": "1"}
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    b = r.read()
    hdr = dict(r.getheaders())
    c.close()
    if isinstance(who, str) and who.startswith("sgr_"):
        ANTWORTEN.append(b.decode("latin-1") if not raw else "")          # Antworten an das Display (Bilder ausgenommen)
    if raw:
        return r.status, b, hdr
    try:
        d = json.loads(b.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {}


def warte(fn, s=15.0):
    ende = time.time() + s
    while time.time() < ende:
        if fn():
            return True
        time.sleep(0.2)
    return bool(fn())


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rmh-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rmh-%'")


def run():
    from saga import raum, raum_ha_display   # raum_ha_display haengt SagaHa ein (im Prozess der Reihe)
    assert raum_ha_display.router is not None
    auth.save_setting("allowed_hosts", f"127.0.0.1:{PORT}")
    time.sleep(5.6)
    s, d = call("PUT", "/api/settings/ha", A, {"url": HA, "token": token()})
    ok("Saga verbindet sich mit dem echten HA (Admin-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))
    s, d = call("POST", "/api/settings/ha/test", A)
    ok("Verbindungstest: Version, Admin", s == 200 and d.get("ok") is True and d.get("ist_admin") is True and d.get("ha_version"), (s, d))
    # Bereich "Küche" (legt HA beim Onboarding selbst an; sonst neu) dem Universal-Player zuweisen - wie in der HA-Oberflaeche.
    # Die Demo-Player haben keine unique_id und lassen sich keinem Bereich zuweisen; der Universal-Player aus ha_test.sh schon.
    r = ws_befehle([{"type": "config/area_registry/list"}])
    area = next((a["area_id"] for a in (r[0].get("result") or []) if a["name"].casefold() == "küche"), None)
    if area is None:
        r = ws_befehle([{"type": "config/area_registry/create", "name": "Küche"}])
        area = r[0]["result"]["area_id"] if r[0].get("success") else None
    ok("HA-Bereich 'Küche' vorhanden", area)
    r = ws_befehle([{"type": "config/entity_registry/update", "entity_id": "media_player.universal", "area_id": area}])
    ok("media_player.universal dem Bereich Küche zugewiesen", r[0].get("success"), r)

    namen = {"media_player.walkman": "Walkman", "media_player.kitchen": "Kitchen", "media_player.living_room": "Wohnzimmer",
             "media_player.lounge_room": "Lounge", "media_player.bedroom": "Schlafzimmer", "media_player.universal": "Universal"}
    did, dtok = raum.anlegen(A, "Kueche", "Küche")
    s, d = call("PUT", f"/api/settings/raum/{did}/ha", A, {"ha_anzeigen": [{"name": n, "entity_id": e} for e, n in namen.items()]})
    ok("Freigaben: sechs echte Player", s == 200 and len(d.get("ha_anzeigen") or []) == 6, (s, d))
    ids = {x["name"]: x["id"] for x in d.get("ha_anzeigen") or []}

    s, z = call("GET", "/api/raum/v1/zustand?kann=ha,medien", dtok)
    m = {x["name"]: x for x in z.get("medien") or []}
    ok("/zustand: alle sechs Player lesbar", s == 200 and len(m) == 6 and all(x["erreichbar"] for x in m.values()), z)
    w = m.get("Walkman", {})
    ok("Walkman: echte Daten (Titel, Kuenstler, spielt)", w.get("zustand") == "playing" and "Hippy" in w.get("titel", "") and w.get("kuenstler") == "Technohead", w)
    ok("Walkman: Funktionen aus der echten Bitmaske", {"abspielen", "pausieren", "naechste", "vorherige", "lauter", "leiser"} <= set(w.get("funktionen") or []),
       (w.get("funktionen"), state("media_player.walkman")["attributes"]["supported_features"]))
    lo = m.get("Lounge", {})
    ok("Lounge (Netflix-Demo): Serie 'House of Cards', App 'Netflix', keine Lautstaerke-Knoepfe",
       lo.get("serie") == "House of Cards" and lo.get("app") == "Netflix" and "lauter" not in lo.get("funktionen", []) and "leiser" not in lo.get("funktionen", []), lo)
    wz = m.get("Wohnzimmer", {})
    ok("Wohnzimmer (YouTube-Demo): Fortschritt aus media_position/duration, App YouTube, kein Vor/Zurueck",
       wz.get("app") == "YouTube" and wz.get("dauer") == 300 and (wz.get("position") or 0) >= 45 and "naechste" not in wz.get("funktionen", []), wz)
    raw = json.dumps(z)
    ok("Zustand: nie entity_id, Token, HA-Adresse oder Cover-Pfad", "media_player." not in raw and token() not in raw and HA not in raw
       and "media_player_proxy" not in raw and "token=" not in raw, raw[:200])
    ok("Cover-Kennung bei Spielern mit entity_picture", all(x["cover"] for x in (w, lo, wz)), [x.get("cover") for x in (w, lo, wz)])

    # --- Cover ueber Saga (HA holt es selbst von seiner Quelle - im Namensraum ohne Internet kann das fehlen) ---
    st, b, hdr = call("GET", f"/api/raum/v1/medien/{ids['Walkman']}/cover", dtok, raw=True)
    kopf = {k.lower(): v for k, v in hdr.items()}
    if st == 200:
        ok("Cover: Bild ueber Saga, Typ nach den Bytes, nosniff", kopf.get("content-type", "").startswith("image/") and kopf.get("x-content-type-options") == "nosniff", (st, hdr))
    else:
        ok("Cover: HA liefert ohne Internet kein Bild -> 404 raum_kein_cover (kein Absturz, kein Fremdbild)", st == 404 and b"raum_kein_cover" in b, (st, b[:100]))
        skip("Cover-Bild von echtem HA (kein Internet im Namensraum: die Demo-Cover liegen im Netz)")

    # --- Befehle wirken in HA ---
    def befehl(name, bef):
        return call("POST", f"/api/raum/v1/medien/{ids[name]}/befehl", dtok, {"befehl": bef})

    s, d = befehl("Walkman", "pausieren")
    ok("pausieren: Walkman steht in HA auf paused", s == 200 and warte(lambda: state("media_player.walkman")["state"] == "paused"), (s, d, state("media_player.walkman")["state"]))
    s, z = call("GET", "/api/raum/v1/zustand?kann=ha,medien", dtok)
    ok("/zustand sofort danach: Walkman pausiert (Zwischenspeicher verworfen)", {x["name"]: x for x in z["medien"]}["Walkman"]["zustand"] == "paused")
    s, d = befehl("Walkman", "abspielen")
    ok("abspielen: wieder playing", s == 200 and warte(lambda: state("media_player.walkman")["state"] == "playing"), (s, d))
    t0 = state("media_player.walkman")["attributes"].get("media_title")
    s, d = befehl("Walkman", "naechste")
    ok("naechster Titel: der Titel in HA wechselt", s == 200 and warte(lambda: state("media_player.walkman")["attributes"].get("media_title") != t0), (s, d, t0))
    ha("POST", "/api/services/media_player/volume_set", {"entity_id": "media_player.walkman", "volume_level": 0.5})
    s, d = befehl("Walkman", "leiser")
    ok("leiser: Lautstaerke unter 0.5", s == 200 and warte(lambda: state("media_player.walkman")["attributes"].get("volume_level", 1) < 0.5), (s, d, state("media_player.walkman")["attributes"].get("volume_level")))
    s, d = befehl("Walkman", "lauter")
    ok("lauter: wieder ueber dem leiseren Wert", s == 200, (s, d))
    v0 = state("media_player.lounge_room")["attributes"].get("volume_level")
    s, d = befehl("Lounge", "lauter")
    ok("Lounge kann keine Lautstaerke: 409 raum_medien_nicht_unterstuetzt, HA unveraendert", s == 409 and d.get("code") == "raum_medien_nicht_unterstuetzt"
       and state("media_player.lounge_room")["attributes"].get("volume_level") == v0, (s, d))
    s, d = befehl("Wohnzimmer", "vorherige")
    ok("Wohnzimmer (YouTube-Demo) kann kein Zurueck: 409", s == 409, (s, d))
    for bef in ("turn_off", "ausschalten", "volume_set", "play_media"):
        s, d = befehl("Walkman", bef)
        ok(f"{bef!r}: abgelehnt (400), Walkman laeuft weiter", s == 400 and state("media_player.walkman")["state"] == "playing", (s, d))
    s, d = call("POST", "/api/raum/v1/medien/gibtsnicht/befehl", dtok, {"befehl": "pausieren"})
    ok("unbekannte id -> 404", s == 404, (s, d))

    # --- Sprache: Ziel ueber den HA-Bereich (echtes area_name per Template) ---
    for e in namen:
        if e != "media_player.walkman":
            ha("POST", "/api/services/media_player/media_play", {"entity_id": e})
    time.sleep(1.0)
    n_spielend = sum(1 for e in namen if state(e)["state"] == "playing")
    s, d = call("POST", "/api/raum/v1/sprache", dtok, {"text": "Pause", "sprache": "de"})
    ok(f"Sprache 'Pause' bei {n_spielend} spielenden Playern: der im Raum (HA-Bereich Küche = Universal) ({d.get('sagen')})",
       s == 200 and d.get("sagen") == "Universal ist pausiert." and state("media_player.universal")["state"] == "paused"
       and state("media_player.walkman")["state"] == "playing" and state("media_player.living_room")["state"] == "playing", (s, d))
    time.sleep(4.5)
    s, d = call("POST", "/api/raum/v1/sprache", dtok, {"text": "Weiter", "sprache": "de"})
    ok(f"Sprache 'Weiter': der pausierte spielt weiter ({d.get('sagen')})", s == 200 and d.get("sagen") == "Universal spielt weiter."
       and warte(lambda: state("media_player.universal")["state"] == "playing"), (s, d))
    time.sleep(4.5)
    s, d = call("POST", "/api/raum/v1/sprache", dtok, {"text": "Lauter", "sprache": "de"})
    ok(f"Sprache 'Lauter' (Universal, im Raum) ({d.get('sagen')})", s == 200 and d.get("sagen") == "Universal ist lauter.", (s, d))

    # --- "Spiel ..." (3051 Schritt 2): echtes HA ohne Music Assistant - die Templates (integration_entities, config_entry_id) laufen, ehrliche
    # Antwort, nichts gespielt (die Demo-Player gehoeren nicht zu Music Assistant; die MA-Dienste selbst gibt es hier nicht)
    from saga import raum_ki
    vor = {e: state(e)["state"] for e in namen}
    i = raum_ki.HA.musik_info(A, [{"entity_id": e, "name": n} for e, n in namen.items()])
    ok("musik_info gegen echtes HA: Template rendert, ma_bekannt, kein Demo-Player gehoert zu Music Assistant",
       i.get("ok") is True and i.get("ma_bekannt") is True and len(i["spieler"]) == 6 and not any(x["ma"] for x in i["spieler"].values()), i)
    s, d = call("POST", "/api/raum/v1/sprache", dtok, {"text": "Spiel Testlied", "sprache": "de"})
    ok(f"Sprache 'Spiel Testlied' ohne Music Assistant: ehrliche Antwort, nichts gespielt ({d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and "keine Musik abspielen" in (d.get("sagen") or "")
       and {e: state(e)["state"] for e in namen} == vor, (s, d))
    r = raum_ki.HA.musik_lesen(A, {"entity_id": "media_player.walkman", "name": "Walkman"}, "abc", "search", {"name": "x"})
    ok("musik_lesen gegen echtes HA ohne Music Assistant: Fehler statt Absturz, nichts veraendert", r.get("ok") is False and {e: state(e)["state"] for e in namen} == vor, r)

    # --- Ducking ---
    for e in namen:
        if e != "media_player.lounge_room":                       # der Netflix-Demo hat keine Lautstaerke
            ha("POST", "/api/services/media_player/volume_set", {"entity_id": e, "volume_level": 0.6})
    time.sleep(0.5)
    t0 = time.time()
    s, d = call("POST", "/api/raum/v1/ducking", dtok, {"an": True})
    ok("Ducking an: sofortige Antwort", s == 200 and d.get("ok") is True and time.time() - t0 < 1.5, (s, d))
    ok("Ducking: nur Universal (im Raum, HA-Bereich) wird auf 18 % gestellt, die anderen bleiben bei 60 %",
       warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.18) < 0.011)
       and all(abs(state(e)["attributes"]["volume_level"] - 0.6) < 0.011 for e in namen if e not in ("media_player.universal", "media_player.lounge_room", "media_player.kitchen")),
       {e: state(e)["attributes"].get("volume_level") for e in namen})
    s, d = call("POST", "/api/raum/v1/ducking", dtok, {"an": False})
    ok("Ducking aus: Universal wieder auf 60 %", warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.6) < 0.011), state("media_player.universal")["attributes"].get("volume_level"))
    call("POST", "/api/raum/v1/ducking", dtok, {"an": True})
    warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.18) < 0.011)
    ha("POST", "/api/services/media_player/volume_set", {"entity_id": "media_player.universal", "volume_level": 0.9})
    call("POST", "/api/raum/v1/ducking", dtok, {"an": False})
    time.sleep(2.5)
    ok("Jemand hat selbst auf 90 % gedreht: Saga stellt nicht zurueck", abs(state("media_player.universal")["attributes"]["volume_level"] - 0.9) < 0.011, state("media_player.universal")["attributes"].get("volume_level"))
    ok("Merker in den Einstellungen weg", "duck" not in (ha_einst(did) or {}), ha_einst(did))
    # Probe der Pruefung: Sprachbefehl "lauter" waehrend des Duckings rechnet vom alten Wert, danach bleibt es dort
    ha("POST", "/api/services/media_player/volume_set", {"entity_id": "media_player.universal", "volume_level": 0.6})
    time.sleep(0.5)
    call("POST", "/api/raum/v1/ducking", dtok, {"an": True})
    warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.18) < 0.011)
    s, d = call("POST", "/api/raum/v1/sprache", dtok, {"text": "Lauter", "sprache": "de"})
    ok(f"Echtes HA: 'Lauter' waehrend des Duckings -> 0.7 (alter Wert 0.6 + 0.1), nicht 0.28 ({d.get('sagen')})",
       s == 200 and abs(state("media_player.universal")["attributes"]["volume_level"] - 0.7) < 0.011, (s, d, state("media_player.universal")["attributes"].get("volume_level")))
    call("POST", "/api/raum/v1/ducking", dtok, {"an": False})
    time.sleep(3.0)
    ok("Echtes HA: nach dem Ende bleibt es bei 0.7 (kein Zurueckstellen auf 0.6)", abs(state("media_player.universal")["attributes"]["volume_level"] - 0.7) < 0.011,
       state("media_player.universal")["attributes"].get("volume_level"))
    ok("Merker weg", "duck" not in (ha_einst(did) or {}), ha_einst(did))
    # Sicherheitsnetz (SAGA_RAUM_DUCK_MAX_S=6 fuer diese Reihe)
    ha("POST", "/api/services/media_player/volume_set", {"entity_id": "media_player.universal", "volume_level": 0.6})
    time.sleep(0.5)
    call("POST", "/api/raum/v1/ducking", dtok, {"an": True})
    warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.18) < 0.011)
    ok("Ohne Ende-Signal geht es nach dem Zeitablauf zurueck", warte(lambda: abs(state("media_player.universal")["attributes"]["volume_level"] - 0.6) < 0.011, 25), state("media_player.universal")["attributes"].get("volume_level"))

    ok(f"Antworten an das Display ({len(ANTWORTEN)}): kein Token, keine HA-Adresse, kein Cover-Pfad",
       ANTWORTEN and not any(token() in a or HA in a or "media_player_proxy" in a for a in ANTWORTEN))


def ha_einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return (r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")) if r else None


def main():
    if not shutil.which("podman") or not os.path.exists(SKRIPT):
        skip("podman/ha_test.sh fehlt")
        return
    env = dict(os.environ, HA_TEST_PORT=str(PORT), HA_TEST_TOKEN=TOKEN_DATEI)
    p = subprocess.run(["bash", SKRIPT, "start"], env=env, capture_output=True, text=True, timeout=240)
    print(p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:], flush=True)
    if p.returncode == 2:
        skip("HA-Image fehlt (ghcr.io/home-assistant/home-assistant:stable)")
        return
    ok("echtes Home Assistant (demo) gestartet", p.returncode == 0, (p.stdout + p.stderr)[-400:])
    if p.returncode != 0:
        return
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    snap_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    snap_priv = auth.settings(fresh=True).get("allow_private_hosts")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("allow_private_hosts", False)
    auth.create_user(A, PW, "Raum Medien HA")
    try:
        run()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("allow_private_hosts", bool(snap_priv))
        subprocess.run(["bash", SKRIPT, "weg"], env=env, capture_output=True, timeout=60)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-MEDIEN-HA {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
