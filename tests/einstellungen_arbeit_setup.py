"""Einrichtung fuer tests/browser_einstellungen_arbeit.js und tests/browser_einstellungen_arbeit_bilder.js (3681, UI-Rework 2/5,
Scheibe 3: Assistentin, Gedaechtnis, Seiten, Kalender, Lesezeichen, Kontakte, Hilfe).

  --setup     KI an (kein Modell noetig - die Einstellungen rufen keins), Konto eaw-web mit Einwilligung (Bereich "Assistentin"
              vollstaendig: Einwilligung, Ideen, Verlauf, Quellen, Meine Daten), Radicale des Laufs freigegeben (127.0.0.1:5232)
              mit zwei Kalendern "Familie" und "Arbeit" -> JSON auf stdout.
  --teardown  Konto weg, KI-Einstellung und freigegebene Hosts zurueck.

Wegwerf-Konto eaw-web. Aufruf (saga-test, im Lauf): PYTHONPATH=tests/pgshim:. python tests/einstellungen_arbeit_setup.py --setup
Die Einstellungen sind im Server 5 s zwischengespeichert: danach etwas warten, bevor die Seite sie zeigt."""
import json
import os
import sys

import auth
import db

USER, PW = "eaw-web", "eaw-Passwort-3681!"
SAVE = os.path.join(os.environ.get("RUN") or os.environ.get("STATE_DIR") or "/tmp", "eaw-save.json")
RAD = os.environ.get("HK_TEST_CALDAV") or ""
RAD_PW = os.environ.get("HK_RAD_PW") or ""


def cleanup():
    from saga.userdata import delete_user_data
    if auth.get_user(USER):
        try:
            delete_user_data(USER, drop_user=True)
        except Exception:  # noqa: BLE001 - Aufraeumen best effort
            pass


def caldav():
    """Zwei Kalender beim Benutzer test der Radicale-Attrappe (schon vorhandene bleiben)."""
    if not (RAD and RAD_PW):
        return False
    import httpx
    for cal, name in (("familie", "Familie"), ("arbeit", "Arbeit")):
        httpx.request("MKCALENDAR", f"{RAD}test/{cal}/", auth=("test", RAD_PW), timeout=10,
                      content='<?xml version="1.0"?><c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop>'
                              f'<d:displayname>{name}</d:displayname></d:prop></d:set></c:mkcalendar>')
    return True


def setup():
    db.wait_ready()
    db.init_schema()
    cleanup()
    st = auth.settings(fresh=True)
    if not os.path.exists(SAVE):
        with open(SAVE, "w") as f:
            json.dump({"ai": st.get("ai") or {}, "allowed_hosts": st.get("allowed_hosts") or ""}, f)
    cur = dict(st.get("ai") or {})
    cur.update(enabled=True, provider="openai", url="http://127.0.0.1:9/v1", model="fake", pinned=["127.0.0.1"],
               groups=[], quota=5, timeout=5, endpoint_note="")
    auth.save_setting("ai", cur)
    hosts = {h for h in (st.get("allowed_hosts") or "").replace(",", " ").split() if h}
    auth.save_setting("allowed_hosts", ", ".join(sorted(hosts | {"127.0.0.1:5232"})))
    auth.create_user(USER, PW, "Eaw Web")
    auth.settings(fresh=True)
    from saga import ai_saga
    ai_saga.grant(USER)
    print(json.dumps({"user": USER, "pw": PW, "caldav": RAD if caldav() else "", "radUser": "test", "radPw": RAD_PW}))


def teardown():
    cleanup()
    if os.path.exists(SAVE):
        with open(SAVE) as f:
            prev = json.load(f)
        auth.save_setting("ai", prev["ai"])
        auth.save_setting("allowed_hosts", prev["allowed_hosts"])
        os.remove(SAVE)
    print("{}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--setup"]:
        setup()
    elif a[:1] == ["--teardown"]:
        teardown()
    else:
        print(__doc__)
        sys.exit(2)
