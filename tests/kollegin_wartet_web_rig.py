"""Vorbereitung fuer tests/browser_kollegin_wartet.js (Saga 2.6, Bugs-DB 2504, UX R6 "Rechte weg"): KI an mit dem
Fake-Modell fake-plan (tests/fakeai.py, startet die Reihe selbst auf HK_FAKEAI_PORT; Rezepte rufen es nicht auf), Stufe
"Plaene", Persona "Marin", Wegwerf-Konto kw-web (Passwort KW_PASS) mit Einwilligung. Dazu Handgriffe, die der Browser
nicht kann: einen Auftrag direkt nach "Wartet auf dich" setzen und die Freigabe einer Seite des zweiten Kontos kw-owner
("R6 Liste", Bearbeiten fuer kw-web) wegnehmen/zurueckgeben (Ziel ohne/mit Zugriff). setup gibt deren Kennung aus.
Einstellungen sind im Server 5 s zwischengespeichert - die Reihe wartet danach.
  PYTHONPATH=tests/pgshim:. KW_PASS=... HK_FAKEAI_PORT=19068 python tests/kollegin_wartet_web_rig.py setup
  PYTHONPATH=tests/pgshim:. python tests/kollegin_wartet_web_rig.py wait <auftrag> [grund]   (Standard kein_zugriff)
  PYTHONPATH=tests/pgshim:. python tests/kollegin_wartet_web_rig.py unshare|share
  PYTHONPATH=tests/pgshim:. python tests/kollegin_wartet_web_rig.py clean          (Einstellungen zurueck, Konto weg)
"""
import json
import os
import sys

import auth
import db

USER, OWNER = "kw-web", "kw-owner"
PREV = os.path.join(os.environ.get("STATE_DIR") or "/tmp", "kw-web-prev.json")


def setup():
    db.wait_ready()
    db.init_schema()
    from saga import ai_plan, ai_saga
    port = int(os.environ.get("HK_FAKEAI_PORT", "19068"))
    cur = auth.settings(fresh=True)
    if not os.path.exists(PREV):
        with open(PREV, "w") as f:
            json.dump({"ai": cur.get("ai"), "persona": cur.get("ai_persona"), "plan": cur.get(ai_plan.SETTING)}, f)
    auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": f"http://127.0.0.1:{port}/v1", "model": "fake-plan",
                             "api_key": "", "groups": [], "timeout": 10, "quota": 0, "context": 8000, "history": True,
                             "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
    auth.save_setting(ai_plan.SETTING, {"level": "plans"})
    auth.save_setting("ai_persona", {"name": "Marin"})
    if not auth.get_user(USER):
        auth.create_user(USER, os.environ["KW_PASS"], "Kim Wartet")
    if not auth.get_user(OWNER):
        auth.create_user(OWNER, os.environ["KW_PASS"] + "-o", "Olli Eigen")
    auth.settings(fresh=True)
    ai_saga.grant(USER)
    print("rig ok", USER, page(), flush=True)


def page():
    """Seite "R6 Liste" von kw-owner (einmal anlegen), fuer kw-web zum Bearbeiten freigegeben -> Kennung."""
    from saga import api_v1, apitok
    with db.connect() as c:
        r = c.execute("SELECT id FROM note WHERE uid=? AND title='R6 Liste' AND deleted_at IS NULL", (OWNER,)).fetchone()
    nid = r[0] if r else api_v1.page_create(apitok.Tok(10 ** 9 + 7, OWNER, "rig", "sga_rig", apitok.SCOPES, None, None),
                                            {"title": "R6 Liste", "markdown": "Start"})[1]["id"]
    share(True, nid)
    return nid


def share(on, nid=None):
    from saga import sharing
    with db.connect() as c, c:
        nid = nid or c.execute("SELECT id FROM note WHERE uid=? AND title='R6 Liste' AND deleted_at IS NULL", (OWNER,)).fetchone()[0]
        if on:
            sharing.set_share(c, OWNER, nid, "user", USER, "edit")
        else:
            sharing.remove_share(c, OWNER, nid, "user", USER)
    return nid


def wait(jid, reason="kein_zugriff"):
    """Auftrag (wartet_ok, eigenes Konto) -> Freigabe + "Wartet auf dich" in EINER Transaktion (der Worker sieht nie 'laeuft')."""
    from saga import jobs
    t = jobs.now()
    with db.connect() as c, c:
        r = c.execute("SELECT uid, state FROM job WHERE id=?", (jid,)).fetchone()
        if not r or r[0] != USER or r[1] != "wartet_ok":
            print("wait: falscher Auftrag", r)
            sys.exit(3)
        jobs._to(c, jid, "wartet_ok", "laeuft", t)
        jobs._to(c, jid, "laeuft", "wartet_dich", t, reason=reason)
    print("wait ok", jid, reason)


def clean():
    from saga import ai_plan
    from saga.userdata import delete_user_data
    if os.path.exists(PREV):
        with open(PREV) as f:
            p = json.load(f)
        if p.get("ai") is not None:
            auth.save_setting("ai", p["ai"])
        auth.save_setting("ai_persona", p.get("persona") or {})
        auth.save_setting(ai_plan.SETTING, p.get("plan") or {})
        os.remove(PREV)
    for u in (USER, OWNER):
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with db.connect() as c, c:
        c.execute("DELETE FROM note_share WHERE owner_uid=? OR target=?", (OWNER, USER))
    print("rig clean")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup":
        setup()
    elif cmd == "wait":
        wait(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "kein_zugriff")
    elif cmd in ("share", "unshare"):
        print(cmd, "ok", share(cmd == "share"))
    elif cmd == "clean":
        clean()
    else:
        print(__doc__)
        sys.exit(2)
