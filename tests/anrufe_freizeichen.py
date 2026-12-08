"""Bugs-DB 3141: Freizeichen beim Anrufer und Klingeln beim Angerufenen bei einem 1:1 ueber einen Knoten (calls.horn +
horn_all, ab Werk an) - mit echtem saga-media und eingebautem Knoten (tests/anrufe_horn_knoten.py, HORN_TLS_SELF).

Vorher verstummte das Freizeichen nach einem Ton: Das Geraet der anrufenden Person verbindet sich schon beim Klingeln mit
dem Knoten, und das galt in Web, iOS und Android als "verbunden" (Freizeichen aus). Der Server-Teil prueft die
Signalisierung ohne Browser: Einladung an B als call.invite (kind group, dm), der Anruf bleibt
"ringing", bis B beitritt (kein frueher Zustandswechsel durch die Verbindung von A mit dem Knoten), erst dann
call.state active. Danach tests/browser_freizeichen.js (30 s ohne Annahme, dann Annahme).

In der Testumgebung Art server (der Browser-Teil startet einen eigenen eingebauten Knoten):
  tools/testumgebung/umgebung.sh lauf server <slot> anrufe_freizeichen.py
FZ_BROWSER=0 laesst den Browser-Teil aus. Wegwerf-Konten ca-fz1 bis ca-fz4."""
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import anrufe_horn_knoten as K  # noqa: E402  setzt HK_TEST_BASE auf die eigene Instanz
import anrufe as A_  # noqa: E402
import auth  # noqa: E402
import db  # noqa: E402
import testkonten as TK  # noqa: E402
from db import connect  # noqa: E402

USERS = (("ca-fz1", "Frida Zeichen"), ("ca-fz2", "Fiete Zeichen"))          # Browser (Chat-Schluessel im Browser)
SUSERS = (("ca-fz3", "Frieda Signal"), ("ca-fz4", "Fiete Signal"))          # Signalisierung ohne Browser
V1USERS = (("ca-fz5", "Frieda Alt"), ("ca-fz6", "Fiete Alt"))               # Browser, Einstellung chat_v3 aus (Roster ohne me)
res = []


def ok(name, cond, info=None):
    res.append(bool(cond))
    print(("OK  " if cond else "FAIL") + " " + name + ("" if cond or info is None else " -> " + str(info)[:600]), flush=True)


def signal():
    """Ohne Browser: 1:1 ueber den Knoten anlegen (via horn), Einladung und Zustand pruefen, nach 6 s noch ringing."""
    from saga import calls as CL
    a, b = A_.Person(SUSERS[0][0]), A_.Person(SUSERS[1][0])
    caps = ["reneg", "want", "bye", "screen2", "multi", "horn", "ws", "frames"]
    for p in (a, b):
        A_.req("PUT", "/api/calls/caps", p.k, {"device": p.dev["id"], "caps": caps})
    chat = A_.dm(a, b)
    sb = A_.Stream(b.k)
    time.sleep(0.5)
    mb = sb.mark()
    cid = os.urandom(16).hex()
    s, r = A_.req("POST", "/api/calls", a.k, {"id": cid, "chat_id": chat, "media": "audio", "device": a.dev["id"], "caps": caps,
                                               "via": "horn", "dev_class": "desktop"})
    k = (r or {}).get("call") or {} if isinstance(r, dict) else {}
    ok(f"1:1 ueber den Knoten angelegt (kind group, topo horn, ringing) ({s})",
       s == 200 and k.get("kind") == "group" and k.get("topo") == "horn" and k.get("state") == "ringing", r)
    if s != 200:
        return
    inv = sb.wait("call.invite", lambda x: x.get("call_id") == cid, since=mb, timeout=8) or {}
    ok("B bekommt call.invite (kind group, dm, nicht still, ring_s)", inv.get("kind") == "group" and inv.get("dm") is True
       and not inv.get("silent") and inv.get("ring_s") == CL.ring_s(), inv)
    time.sleep(6)
    s, r = A_.req("GET", f"/api/calls/{cid}", b.k)
    k = (r or {}).get("call") or {} if isinstance(r, dict) else {}
    ok(f"nach 6 s: Anruf noch ringing, Einladung von B ringing (Android: stillRinging) ({s})",
       s == 200 and k.get("state") == "ringing" and k.get("invite") == "ringing" and not k.get("mine"), k)
    st = [e for e in sb.ev[mb:] if e[0] == "call.state" and (e[1] or {}).get("call_id") == cid]
    ok("kein call.state an B, solange B nicht beigetreten ist", not st, st)
    A_.req("POST", f"/api/calls/{cid}/end", a.k, {"reason": "hangup", "device": a.dev["id"]})
    sb.close()


def browser(users=USERS, v3=True):
    if os.environ.get("FZ_BROWSER") == "0":
        print("SKIP Browser-Test (FZ_BROWSER=0)")
        return
    pw = os.environ.get("PLAYWRIGHT") or "/opt/npm-tools/node_modules/playwright"
    if not shutil.which("node") or not os.path.exists(pw):
        ok("Browser-Test: node und Playwright vorhanden", False)
        return
    env = dict(os.environ, SAGA_BASE=f"http://127.0.0.1:{K.PORT}", SAGA_USER=users[0][0], SAGA_PASS=K.PW,
               SAGA_USER2=users[1][0], SAGA_PASS2=K.PW, HX_TLS_SELF="1", PLAYWRIGHT=pw, PW_CHANNEL="chromium",
               PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
               FZ_V3="1" if v3 else "0")
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        env.pop(k, None)
    try:
        r = subprocess.run(["node", os.path.join(HERE, "browser_freizeichen.js")], env=env, capture_output=True, text=True, timeout=600)
        rc, out = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        rc, out = -1, out.decode("utf-8", "replace") if isinstance(out, bytes) else out
    print("\n".join("  [browser] " + x for x in out.splitlines() if x.strip()), flush=True)
    ok(f"Browser{'' if v3 else ' (chat_v3 aus: Teilnehmerliste ohne me)'}: Freizeichen und Klingeln bis zur Annahme (rc {rc})", rc == 0)


def main():
    db.wait_ready()
    db.init_schema()
    prev = auth.settings(fresh=True)
    keep = {k: prev.get(k) for k in ("chat_enabled", "share_group_scope", "calls", "chat_v3")}
    A_.cleanup()
    auth.save_setting("chat_enabled", True)
    auth.save_setting("share_group_scope", False)
    for u, n in USERS + SUSERS + V1USERS:
        auth.get_user(u) or auth.create_user(u, K.PW, n)
    TK.ohne_einfuehrung(None, [u for u, _ in USERS + V1USERS])
    media, node = K.build("saga-media", "media", "SAGA_MEDIA_BIN"), K.build("gjallarhorn", "gjallarhorn", "GJALLARHORN_BIN")
    ok(f"saga-media und gjallarhorn gebaut ({bool(media)}, {bool(node)})", media and node)
    try:
        if media and node:
            K.flag(False)
            t = K.start(media, node)
            ok(f"Instanz mit saga-media laeuft ({t and round(t, 2)} s)", t is not None)
            if t is not None:
                K.flag(True)                           # calls.horn an, horn_all ab Werk an: 1:1 ueber den Knoten
                n = K.wait(K.node_ready, 25)
                ok("eingebauter Knoten bereit", n is not None)
                if n:
                    signal()
                    browser()
                    # Ticket 3314: Stufe 3 aus - Teilnehmerliste ohne me (roster ohne Konto), "bin ich es" nur ueber die Kennung
                    auth.save_setting("chat_v3", False)
                    auth._settings_cache["v"] = None
                    time.sleep(6)                          # die Instanz liest Einstellungen mit bis zu 5 s Verzug
                    browser(V1USERS, False)
                else:
                    print(K.log_text()[-4000:])
    finally:
        for x in A_.STREAMS:
            x.close()
        K.stop()
        errs = K.log_text().count("Traceback")
        ok(f"Instanz mit Knoten: Serverfehler {errs}", errs == 0)
        if errs:
            print(K.log_text()[-6000:])
        for k, v in keep.items():
            if k == "chat_v3":
                auth.save_setting(k, True if v is None else v)     # Standard an
            elif v is not None:
                auth.save_setting(k, v)
        auth._settings_cache["v"] = None
        A_.cleanup()
        with connect() as c, c:
            c.execute("DELETE FROM horn_node WHERE builtin=1 AND name='localhost'")
        shutil.rmtree(K.STATE, ignore_errors=True)
    n = sum(res)
    print(f"\nFREIZEICHEN {n}/{len(res)} - {'ALLES GRUEN' if n == len(res) else 'FEHLER'}")
    sys.exit(0 if res and n == len(res) else 1)


if __name__ == "__main__":
    main()
