"""Veroeffentlichte Seiten mit synchronisierten Bloecken: eingesetzt wird wie beim Lesen in der App (synced.expand) -
eine Kopie bekommt ihren Inhalt, in diesem Inhalt wird keine weitere Kopie eingesetzt.
Konten 'sp-<16 hex>', raeumt auf. Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
import os
import secrets
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import auth  # noqa: E402
import synced_blocks as sb  # noqa: E402
from db import connect  # noqa: E402

ok, req, P, save, get, stored, synced_of = sb.ok, sb.req, sb.P, sb.save, sb.get, sb.stored, sb.synced_of
SYNC = sb.SYNC
A = "sp-" + secrets.token_hex(8)


def page(title, bl):
    s, d = req("POST", "/api/notes", A, {"title": title})
    nid = d["id"]
    s, d = save(nid, bl, A, hdr=SYNC)
    assert s == 200, (s, d)
    return nid


def original(title, inhalt):
    nid = page(title, [{"id": "o", "type": "synced", "data": {"blocks": inhalt}}])
    return nid, synced_of(stored(nid))["data"]["sid"]


def tog(bid, inner):
    return {"id": bid, "type": "toggle", "data": {"title": "t", "blocks": inner}}


def run():
    _, innen = original("SP innen", [P("i", "Wort-Innen")])
    na, mitte = original("SP mitte", [P("m", "Wort-Mitte"), tog("t", [{"id": "k2", "type": "synced", "data": {"sid": innen}}])])
    eigen = [P("e", "Wort-Eigen"), tog("t2", [{"id": "k3", "type": "synced", "data": {"sid": innen}}])]
    _, lokal = original("SP Original hier", eigen)
    nb = page("SP Kopie", [P("s", "Wort-Seite"), {"id": "k", "type": "synced", "data": {"sid": mitte}}])
    nc = page("SP direkt", [{"id": "k", "type": "synced", "data": {"sid": innen}}])
    req("PUT", "/api/account/public-name", A, {"name": "sp" + secrets.token_hex(3)})

    def oeffentlich(nid):
        s, d = req("PUT", f"/api/notes/{nid}/publish", A, {})
        s2, html = req("GET", sb.urllib.parse.urlparse(d.get("url") or "").path, None, raw=True)
        assert s == 200 and s2 == 200, (s, d, s2)
        return html

    html = oeffentlich(nb)
    ok("Kopie zeigt ihren Inhalt", "Wort-Mitte" in html and "Wort-Seite" in html, html[-1500:])
    ok("im Inhalt einer Kopie wird keine weitere eingesetzt", "Wort-Innen" not in html, html[-1500:])
    ok("eine direkte Kopie erscheint weiter", "Wort-Innen" in oeffentlich(nc))
    ok("eine Kopie im Original der Seite selbst erscheint weiter", "Wort-Innen" in oeffentlich(na))
    ok("dasselbe in der App (Lesen setzt nur eine Stufe ein)", "Wort-Innen" not in get(nb, A)["body"] and "Wort-Mitte" in get(nb, A)["body"])


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'sp-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'sp-%'")
        c.execute("DELETE FROM synced_block WHERE owner LIKE 'sp-%'")


def main():
    from saga.i18n import set_lang
    set_lang("de")
    cleanup()
    keep = auth.settings(fresh=True).get("share_enabled")
    auth.save_setting("share_enabled", True)
    auth.create_user(A, "Publish-Pass-1234", "Pia Publik")
    time.sleep(5.6)
    try:
        run()
    except Exception:
        import traceback
        traceback.print_exc()
        sb.res.append(False)
    finally:
        cleanup()
        auth.save_setting("share_enabled", keep)


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_PUBLISH {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
