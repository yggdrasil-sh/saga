"""Vorbereitung fuer tests/browser_kollegin_wartet.js (Saga 2.6, Bugs-DB 2504, UX R6 "Rechte weg"), auch fuer
browser_kollegin_auftraege.js und browser_kollegin_plan.js (2720): KI an mit dem Fake-Modell fake-plan (tests/fakeai.py,
startet die Reihe selbst auf HK_FAKEAI_PORT; Rezepte rufen es nicht auf), Stufe "Plaene", Persona "Marin", frisches
Wegwerf-Konto KW_USER (Standard kw-web, Passwort KW_PASS) mit Einwilligung. Dazu Handgriffe, die der Browser nicht kann:
einen Auftrag direkt nach "Wartet auf dich" setzen und die Freigabe einer Seite des zweiten Kontos kw-owner ("R6 Liste",
Bearbeiten fuer kw-web) wegnehmen/zurueckgeben (Ziel ohne/mit Zugriff). setup gibt deren Kennung aus; "setup sommerfest"
legt statt dessen die eigene Seite "Sommerfest" an (ohne kw-owner) und gibt deren Kennung aus.
"setup leer" (browser_kollegin_say.js, 2604) legt weder Seite noch kw-owner an; "admin" legt dazu den Wegwerf-Admin
<KW_USER>-adm an und gibt ein Cookie fuer den Admin-Bereich aus (wie tests/ki.py Admin).
Einstellungen sind im Server 5 s zwischengespeichert - die Reihe wartet danach.
  PYTHONPATH=tests/pgshim:. KW_PASS=... HK_FAKEAI_PORT=19068 [KW_USER=kw-web] \\
    python tests/kollegin_wartet_web_rig.py setup [sommerfest|leer]
  PYTHONPATH=tests/pgshim:. KW_PASS=... [KW_USER=...] python tests/kollegin_wartet_web_rig.py admin
  PYTHONPATH=tests/pgshim:. python tests/kollegin_wartet_web_rig.py wait <auftrag> [grund]   (Standard kein_zugriff)
  PYTHONPATH=tests/pgshim:. python tests/kollegin_wartet_web_rig.py unshare|share
  PYTHONPATH=tests/pgshim:. [KW_USER=...] python tests/kollegin_wartet_web_rig.py clean   (Einstellungen zurueck, Konten weg)
"""
import json
import os
import sys

import auth
import db

USER, OWNER = os.environ.get("KW_USER") or "kw-web", "kw-owner"
ADMIN = USER + "-adm"
PREV = os.path.join(os.environ.get("STATE_DIR") or "/tmp", USER + "-prev.json")


def setup(mode=""):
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
    from saga.userdata import delete_user_data
    if auth.get_user(USER):                                # frisch: Reste eines abgebrochenen Laufs (Auftraege, Seiten) weg
        delete_user_data(USER, drop_user=True)
    auth.create_user(USER, os.environ["KW_PASS"], "Kim Wartet")
    if mode not in ("sommerfest", "leer") and not auth.get_user(OWNER):
        auth.create_user(OWNER, os.environ["KW_PASS"] + "-o", "Olli Eigen")
    auth.settings(fresh=True)
    ai_saga.grant(USER)
    print("rig ok", USER, sommerfest() if mode == "sommerfest" else "-" if mode == "leer" else page(), flush=True)


def admin():
    """Wegwerf-Admin ADMIN (frisch) -> Cookie hk_admin (signiert wie die SessionMiddleware von admin.py)."""
    import base64, hashlib, secrets, time
    from itsdangerous import TimestampSigner
    from saga.userdata import delete_user_data
    db.wait_ready()
    if auth.get_user(ADMIN):
        delete_user_data(ADMIN, drop_user=True)
    auth.create_user(ADMIN, os.environ["KW_PASS"] + "-a", "Ada Admin", is_admin=True)
    sa = TimestampSigner(hashlib.sha256(("hk-admin|" + auth.SECRET).encode()).hexdigest())
    d = {"aid": ADMIN, "ep": time.time() + 5, "csrf": "rig-" + secrets.token_hex(6)}
    print(sa.sign(base64.b64encode(json.dumps(d).encode())).decode(), flush=True)


def _tok(uid):
    from saga import apitok
    return apitok.Tok(10 ** 9 + 7, uid, "rig", "sga_rig", apitok.SCOPES, None, None)


def sommerfest():
    """Eigene Seite "Sommerfest" von KW_USER (auftraege/plan: Konflikt, "Ich lese dafuer", Rueckfrage) -> Kennung."""
    from saga import api_v1
    md = "Pavillon und Grillkohle sind noch offen."
    return api_v1.page_create(_tok(USER), {"title": "Sommerfest", "markdown": md})[1]["id"]


def page():
    """Seite "R6 Liste" von kw-owner (einmal anlegen), fuer kw-web zum Bearbeiten freigegeben -> Kennung."""
    from saga import api_v1
    with db.connect() as c:
        r = c.execute("SELECT id FROM note WHERE uid=? AND title='R6 Liste' AND deleted_at IS NULL", (OWNER,)).fetchone()
    nid = r[0] if r else api_v1.page_create(_tok(OWNER), {"title": "R6 Liste", "markdown": "Start"})[1]["id"]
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
    for u in (USER, OWNER, ADMIN):
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with db.connect() as c, c:
        c.execute("DELETE FROM note_share WHERE owner_uid=? OR target=?", (OWNER, USER))
    print("rig clean")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup":
        setup(sys.argv[2] if len(sys.argv) > 2 else "")
    elif cmd == "wait":
        wait(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "kein_zugriff")
    elif cmd == "admin":
        admin()
    elif cmd in ("share", "unshare"):
        print(cmd, "ok", share(cmd == "share"))
    elif cmd == "clean":
        clean()
    else:
        print(__doc__)
        sys.exit(2)
