"""Gedaechtnis-Archiv: Geheimnisfilter (2675, saga/memory_geheim.py, docs/MEMORY.md 15.3).

Prueft: Faelle aus tests/vectors/archiv_geheim.json (synthetische Werte im echten Format, in Teilen gespeichert, damit kein
Secret-Scanner anschlaegt) - positiv: Wert weg, Marke [GEHEIM:<art>], Umgebung bleibt; negativ: unveraendert (Git-SHA,
UUID, Digest, Author, Zaehler, Platzhalter, Pfade, Fliesstext). Zweiter Lauf schwaerzt nichts mehr. Client
tools/claude-code/saga_archiv.py: Block GEHEIM-ANFANG..ENDE Zeichen fuer Zeichen gleich, gleiche Ausgaben. sensible_quelle
(Dateien mit Zugangsdaten, Schluesselbund, Umgebung). Bekannte Werte: auch URL- und Base64-kodiert; bekannte_werte(uid)
kennt auth.SECRET_FIELDS (ai_embed.api_key), Umgebungsvariablen mit verdaechtigem Namen und eigene Zugangsdaten des Kontos
(immich_key), nicht die eines anderen Kontos; die Werte des Servers nur fuer Admin-Konten (sonst Orakel). Laufzeit 200 KB
< 1 s, pathologische Eingaben linear (Zeit 200 KB / 50 KB <= 12, je bester von drei Laeufen, CPU-Zeit <= 2,5 s; Filter, Schnitt,
sensible Quelle, Schreibziel). Befehlsargumente als Matrix (Option x Form). Schreiben in sensible Dateien
(sensibel_schreiben/schreib_ziel, auch Bash > und tee), Passwortdateien, Schnittkante (schnitt), Unicode (Zeichen ohne Breite
nur zwischen ASCII, Vollbreite).
Nichts davon im Log.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_archiv_geheim.py"""
import contextlib
import importlib.util
import io
import json
import os
import secrets
import sys
import time
from urllib.parse import quote

import db

db.wait_ready()
import auth  # noqa: E402
from saga import memory_geheim as G  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join(HERE, "..", "tools", "claude-code", "saga_archiv.py")
HOOKS = os.path.join(HERE, "..", "tools", "claude-code", "saga_hooks.py")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def j(x):
    return "".join(x) if isinstance(x, list) else x


def lade(pfad, name):
    sp = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def client_modul():
    sys.path.insert(0, os.path.dirname(CLIENT))
    sp = importlib.util.spec_from_file_location("saga_archiv_client", CLIENT)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def block(pfad):
    s = open(pfad, encoding="utf-8").read()
    a = s.index("# --- GEHEIM-ANFANG")
    e = s.index("# --- GEHEIM-ENDE ---")
    return s[s.index("\n", a):e]


def matrix_faelle():
    """(name, text, worte) - Optionen mit Passwort x Formen; synthetische Werte."""
    w1 = "Kq7vRt2mWx"
    ww = ["Wolke4", "Tanne7", "Apfel9"]
    phr = " ".join(ww)
    out = []
    formen_sp = [("ohne", w1, [w1]), ("dq", '"' + phr + '"', ww), ("sq", "'" + phr + "'", ww)]
    formen_eq = [("=ohne", w1, [w1]), ("=dq", '"' + phr + '"', ww), ("=sq", "'" + phr + "'", ww)]
    namen = ["passphrase", "password", "passwd", "pass", "pw", "pwd", "secret", "token", "api-key", "apikey", "auth-key",
             "authkey", "setup-key", "psk", "db-password", "client-secret", "github-token", "access-key", "private-key",
             "root_password", "admin-pass"]
    for nm in namen:
        for d in ("--", "-"):
            for f, v, w in formen_sp:
                out.append((f"{d}{nm} {f}", f"tool run {d}{nm} {v} --weiter x", w))
            for f, v, w in formen_eq:
                out.append((f"{d}{nm}{f}", f"tool run {d}{nm}={v} --weiter x", w))
    befehle = [("sshpass -p", "sshpass -p {v} ssh host", "sp"), ("sshpass -p angehaengt", "sshpass -p{v} ssh host", "an"),
               ("mysql -p", "mysql -u root -p{v} db", "an"), ("mysqldump -p", "mysqldump -u r -p{v} db", "an"),
               ("7z -p", "7z x archiv.7z -p{v}", "an"), ("docker login -p", "docker login -u bob -p {v} reg.example", "sp"),
               ("podman login -p", "podman login -u bob -p {v} reg.example", "sp"),
               ("mongosh -p", "mongosh -u admin -p {v} --host db", "sp"), ("usermod -p", "usermod -p {v} bob", "sp"),
               ("zip -P", "zip -P {v} a.zip datei", "sp"), ("unzip -P", "unzip -P {v} a.zip", "sp"),
               ("mosquitto_pub -P", "mosquitto_pub -h b -u bob -P {v} -t x -m 1", "sp"),
               ("mosquitto_sub -P", "mosquitto_sub -u bob -P {v} -t x", "sp"), ("redis-cli -a", "redis-cli -h db -a {v} ping", "sp"),
               ("ldapsearch -w", "ldapsearch -x -D cn=a -w {v} -b dc=x", "sp"), ("ldapwhoami -w angehaengt", "ldapwhoami -D cn=a -w{v}", "an"),
               ("influx -password", "influx -username a -password {v} -execute x", "sp"),
               ("htpasswd -b", "htpasswd -b /etc/x.htpasswd bob {v}", "sp"),
               ("nmcli password", "nmcli dev wifi connect MeinNetz password {v}", "sp"),
               ("wpa_passphrase", "wpa_passphrase MeinNetz {v}", "sp"), ("wpa_passphrase SSID in Anfuehrungszeichen", 'wpa_passphrase "Mein Netz" {v}', "sp"),
               ("rclone obscure", "rclone obscure {v}", "sp"),
               ("echo | password-stdin", "echo {v} | docker login --password-stdin -u bob reg", "sp"),
               ("echo | vncpasswd", "echo {v} | vncpasswd -f > ~/.vnc/passwd", "sp"),
               ("printf | passwd", "printf {v} | passwd --stdin bob", "sp"),
               ("echo -n | cryptsetup", "echo -n {v} | cryptsetup luksOpen /dev/sdb1 x", "sp"),
               ("echo | wg pubkey", "echo {v} | wg pubkey", "sp"),
               # 5b: Passwort ueber die Standardeingabe
               ("echo | sudo -S", "echo {v} | sudo -S apt update", "sp"), ("printf | sudo -S", "printf {v} | sudo -S ls /root", "sp"),
               ("echo | sudo -kS", "echo {v} | sudo -kS reboot", "sp"), ("echo | sudo --stdin", "echo {v} | sudo --stdin id", "sp"),
               ("ssh 'echo | sudo -S'", "ssh host \"echo {v} | sudo -S reboot\"", "sp"),
               ("echo | kinit", "echo {v} | kinit bob@EXAMPLE.ORG", "sp"), ("echo | smbpasswd", "echo {v} | smbpasswd -s -a bob", "sp"),
               ("echo | openconnect", "echo {v} | openconnect --passwd-on-stdin vpn.example", "sp"),
               ("echo | gpg --passphrase-fd", "echo {v} | gpg --batch --passphrase-fd 0 -d f.gpg", "sp"),
               ("echo | smbclient", "echo {v} | smbclient //h/s -U bob", "sp"), ("echo | pass insert", "echo {v} | pass insert -e x", "sp"),
               ("echo | zfs load-key", "echo {v} | zfs load-key tank", "sp"), ("echo | pveum passwd", "echo {v} | pveum passwd bob@pve", "sp"),
               ("sudo -S <<<", "sudo -S true <<< {v}", "sp"), ("cryptsetup <<<", "cryptsetup luksOpen /dev/sdb1 x <<< {v}", "sp"),
               ("kinit <<<", "kinit bob <<< {v}", "sp"), ("pass insert <<<", "pass insert -m x <<< {v}", "sp"),
               ("zfs load-key <<<", "zfs load-key -L prompt tank <<< {v}", "sp"), ("pveum passwd <<<", "pveum passwd root@pam <<< {v}", "sp"),
               ("htdigest <<<", "htdigest -c f realm bob <<< {v}", "sp"), ("smbpasswd <<<", "smbpasswd -a bob <<< {v}", "sp")]
    for name, t, art in befehle:
        for f, v, w in formen_sp:
            out.append((f"{name} {f}", t.format(v=v), w))
    # Benutzer:Passwort, Wert nach :
    for name, t in [("curl -u", "curl -u bob:{v} https://x"), ("curl --user", "curl --user bob:{v} https://x"),
                    ("curl --user=", "curl --user=bob:{v} https://x"), ("smbclient -U", "smbclient //h/s -U bob%{v}")]:
        for f, v, w in formen_sp:
            out.append((f"{name} {f}", t.format(v=v), w))
    for q in ('"', "'"):
        out.append((f"curl -u {q}bob:..{q}", f"curl -u {q}bob:{phr}{q} https://x", ww))
        out.append((f"smbclient -U {q}bob%..{q}", f"smbclient //h/s -U {q}bob%{phr}{q}", ww))
        out.append((f"echo {q}u:..{q} | chpasswd", f"echo {q}bob:{phr}{q} | chpasswd", ww))
        out.append((f"chpasswd <<< {q}u:..{q}", f"chpasswd <<< {q}bob:{phr}{q}", ww))
        out.append((f"openssl -passin {q}pass:..{q}", f"openssl rsa -in k.pem -passin {q}pass:{phr}{q} -out x", ww))
        out.append((f"openssl -passout {q}pass:..{q}", f"openssl genrsa -aes256 -passout {q}pass:{phr}{q} 4096", ww))
        out.append((f"PGPASSWORD={q}..{q} psql", f"PGPASSWORD={q}{phr}{q} psql -h db -U a", ww))
        out.append((f"printf mehrere Argumente {q}", f"printf {q}%s\\n{q} {q}{ww[0]}{q} {q}{ww[1]} {ww[2]}{q} | passwd bob", ww))
        out.append((f"SSHPASS={q}..{q}", f"SSHPASS={q}{phr}{q} sshpass -e ssh host", ww))
    out.append(("echo u:X | chpasswd", f"echo bob:{w1} | chpasswd", [w1]))
    out.append(("chpasswd <<< u:X", f"chpasswd <<< bob:{w1}", [w1]))
    out.append(("openssl -pass pass:X", f"openssl enc -aes-256-cbc -pass pass:{w1} -in a", [w1]))
    out.append(("PGPASSWORD=X pg_dump", f"PGPASSWORD={w1} pg_dump -h db -U a x", [w1]))
    out.append(("SSHPASS=X", f"SSHPASS={w1} sshpass -e ssh host", [w1]))
    out.append(("PIN Ziffern als Option", "ykman piv access change-pin --pin 482913", ["482913"]))
    return out



def pruefung_matrix(cl):
    """2675 fuenfte Runde: Befehlsargumente als Klasse - jede Option mit Passwort x {ohne Anfuehrungszeichen, "..." mit
    Leerzeichen, '...' mit Leerzeichen, =-Form}: alle Woerter des Werts weg, zweiter Lauf schwaerzt nichts, Client gleich."""
    fehlt = []
    faelle = matrix_faelle()
    for name, t, worte in faelle:
        o, n = G.schwaerzen(t)
        if [w for w in worte if w in o] or (worte and n == 0) or G.schwaerzen(o) != (o, 0) or cl.schwaerzen(t) != (o, n):
            fehlt.append((name, o))
    ok(f"Matrix Befehlsargumente: {len(faelle)} Faelle, alle Woerter des Werts weg", len(faelle) >= 300 and not fehlt, fehlt[:5])
    bleibt = ["docker run -u 1000:1000 alpine", "git commit --no-password x", "ansible-playbook --ask-pass site.yml",
              "docker login --password-stdin", "pytest --token-file tok.txt", "ssh -p 2222 host", "mysql -p db",
              "git log -p file", "zip -r a.zip dir", "--password-file /run/pw", "openssl enc -pass env:PW -in a",
              "openssl rsa -passin file:pw.txt", "--token=${TOKEN}", '--password "$DB_PASS"', "terraform apply -var token_ttl=3600",
              "--- PASS: TestArchiv/leer (0.01s)", "echo hallo | grep x", "sudo apt update", "cat x <<< y",
              "sudo -S true <<< $PW", "echo $PW | sudo -S id"]
    for t in ("sudo -S true <<< 'Kq7vRt2mWx'", "echo Kq7vRt2mWx | sudo -S apt update", "SSHPASS=Kq7vRt2mWx sshpass -e ssh host"):
        o = G.schwaerzen(t)[0]
        ok(f"Matrix: Rest des Befehls bleibt lesbar ({t.split()[0]})", "Kq7vRt2mWx" not in o and ("apt update" in o or "sudo -S true" in o
           or "sshpass -e ssh host" in o), o)
    falsch = [(t, G.schwaerzen(t)[0]) for t in bleibt if G.schwaerzen(t)[1]]
    ok("Matrix: Schalter, Pfade, Verweise, Platzhalter und uid:gid bleiben", not falsch, falsch)


def admin(uid, an_):
    with db.connect() as c, c:
        c.execute("UPDATE users SET is_admin=? WHERE username=?", (1 if an_ else 0, uid))
    G.vergessen()


def main():
    vec = json.load(open(os.path.join(HERE, "vectors", "archiv_geheim.json"), encoding="utf-8"))
    cl = client_modul()
    # --- Faelle -------------------------------------------------------------------------------------------------------
    for f in vec["positiv"]:
        txt = j(f["text"])
        out, n = G.schwaerzen(txt)
        weg = all(j(w) not in out for w in f["weg"])
        marke = "[GEHEIM:" + f["art"] + "]" in out if f.get("art") else "[GEHEIM:" in out
        bleibt = all(b in out for b in f.get("bleibt") or ())
        ok(f"positiv: {f['name']}", weg and marke and bleibt and n >= 1, f"weg={weg} marke={marke} bleibt={bleibt} n={n}")
        out2, n2 = G.schwaerzen(out)
        ok(f"positiv zweiter Lauf ohne Aenderung: {f['name']}", out2 == out and n2 == 0, n2)
        ok(f"Client gleich: {f['name']}", cl.schwaerzen(txt) == (out, n))
    for f in vec["negativ"]:
        out, n = G.schwaerzen(f["text"])
        if f.get("unveraendert"):
            ok(f"negativ unveraendert: {f['name']}", out == f["text"] and n == 0, out)
        else:
            ok(f"negativ: {f['name']}", out == f.get("gleich") and n == 0, out)
        ok(f"Client gleich: {f['name']}", cl.schwaerzen(f["text"]) == (out, n))
    ok(f"genug Faelle ({len(vec['positiv'])} positiv, {len(vec['negativ'])} negativ)", len(vec["positiv"]) >= 110 and len(vec["negativ"]) >= 35)
    # --- Gleichheit Client/Server -----------------------------------------------------------------------------------------
    ok("Client-Block GEHEIM-ANFANG..ENDE Zeichen fuer Zeichen wie saga/memory_geheim.py",
       block(CLIENT) == block(os.path.join(HERE, "..", "saga", "memory_geheim.py")))
    ok("Client: gleiche Musterliste und Version", [(a, r.pattern) for a, r in cl.TOKENS] == [(a, r.pattern) for a, r in G.TOKENS]
       and cl.GEHEIM_VERSION == G.GEHEIM_VERSION)
    # 3986: der Prompt-Hook (saga_hooks.py) traegt denselben Block und schickt die Eingabe nur geschwaerzt
    ok("Hook-Block GEHEIM-ANFANG..ENDE Zeichen fuer Zeichen wie saga/memory_geheim.py",
       block(HOOKS) == block(os.path.join(HERE, "..", "saga", "memory_geheim.py")))
    hk = lade(HOOKS, "saga_hooks_3986")
    gesendet = []
    hk.load_config = lambda: {"url": "https://saga.example.invalid", "timeout": 5}
    hk.token = lambda cfg, budget: "sga_test"
    hk.call = lambda url, tok, method, path, body, budget: gesendet.append((path, body)) or {}
    hk.run({"hook_event_name": "UserPromptSubmit", "prompt": "Mein Passwort ist Wolkenfarn73xq, export GH_TOKEN=ghp_" + "a1B2" * 9
            + " - bitte die Konfiguration anpassen", "cwd": "/"})
    txt = gesendet[0][1]["text"] if gesendet else ""
    ok("3986 Hook: Prompt geht geschwaerzt an recall (Passwort-Wert und Token weg, Marken da, Rest bleibt)",
       gesendet and gesendet[0][0] == "/api/v1/memory/recall" and "Wolkenfarn73xq" not in txt and "ghp_" not in txt
       and "[GEHEIM:" in txt and "Konfiguration anpassen" in txt and hk.VERSION == "4", (gesendet, ))
    # --- sensible Quellen -----------------------------------------------------------------------------------------------
    for s in ("cat .env", "/home/x/app/.env.production", "~/.ssh/id_ed25519", "cat ~/.config/saga/hooks.json", "less server.pem",
              "security find-generic-password -s saga -w", "printenv", "env | sort", "cat ~/.netrc", "kubectl get secret db -o yaml",
              "cat /srv/x/credentials.json", "op read op://vault/item/pw",
              # 2675 Pruefung: Ausgaben von Passwort-Werkzeugen
              "bw get password github", "bw unlock --raw", "pass email/arbeit", "cd x && pass show web", "rbw get forge",
              "secret-tool lookup service saga", "security find-generic-password -s saga -wa", "cat /run/secrets/db_password",
              "kubectl get secret db -o json", "op item get Bank", "vault kv get secret/app", "gpg -d brief.gpg",
              "gpg --decrypt brief.gpg", "gpg -qd x.gpg", "age -d -i schluessel.txt f.age", "sops -d secrets.enc.yaml",
              "sops --decrypt x.yaml",
              # 2675 dritte Runde: Passwortdateien, Token-Erzeugung
              "cat /etc/restic/pw", "cat ~/.borg-passphrase", "cat ~/.vault-token", "cat passwords.txt",
              "echo 'x' | sudo tee /etc/restic/pw", "export RESTIC_PASSWORD_FILE=/etc/restic/pw && restic snapshots",
              "gitea admin user generate-access-token -u ci", "pveum user token add root@pam ci",
              "pvesh create /access/users/root@pam/token/ci", "curl -s -X POST https://nb.example.test/api/setup-keys -d x"):
        ok(f"sensible Quelle: {s}", G.sensible_quelle(s) and cl.sensible_quelle(s))
    for s in ("cat README.md", "ls -la", "git log --oneline -3", "~/.ssh/id_ed25519.pub", "python3 tools/i18n.py check",
              "grep -n token_hash saga/apitok.py", "/srv/saga-test/env.sh", "environment.yml", "pass ls", "pass insert web",
              "gpg --verify x.sig", "sops --encrypt x.yaml", "age -e -r alter f", "kubectl get pods", "echo bypass",
              "pip install passlib", "git push -u origin main", "grep -rn password saga/", "vim saga/password_reset.py",
              "grep -n password_hash auth.py", "pytest tests/test_passwords.py", "pveum user list"):
        ok(f"keine sensible Quelle: {s}", not G.sensible_quelle(s) and not cl.sensible_quelle(s))
    # --- Schreiben in sensible Dateien, Schnittkante --------------------------------------------------------------------
    for nm, pf, soll in (("Write", "/home/x/.netrc", True), ("Edit", "/x/app/.env.local", True), ("MultiEdit", "/x/.ssh/id_ed25519", True),
                         ("NotebookEdit", "/x/credentials.ipynb", True), ("Write", "/x/src/main.py", False), ("Bash", "/x/.env", False),
                         ("Write", "/home/x/.config/saga/hooks.json", True), ("Write", "\n/x/.env\nPW geheim", True),
                         ("Write", "/x/src/a.py\n/x/app/.env", True), ("Write", "/x/src/a.py\nload_dotenv('.env')", False),
                         ("Bash", "echo 'x' | sudo tee /etc/restic/pw", True), ("Bash", "cat > ~/.netrc <<EOF\nmachine h", True),
                         ("Bash", "printf x >> /x/.env.local", True), ("Bash", "ls > out.txt", False),
                         ("Bash", "make 2>&1 | tee build.log", False)):
        ok(f"sensibel_schreiben {nm} {pf!r} = {soll}", G.sensibel_schreiben(nm, pf) == soll == cl.sensibel_schreiben(nm, pf))
    ok("schreib_ziel: Pfad des Ziels", G.schreib_ziel("Bash", "echo 'x' | tee -a /etc/restic/pw") == "/etc/restic/pw"
       and G.schreib_ziel("Write", "\n/x/.env\nPW geheim") == "/x/.env")
    gh = "gh" + "p_" + "Ab3" * 4
    for name, txt, ende, weg in (("Token-Anfang vor der Marke", "echo x " + gh + "\n[… 9 Zeichen gekürzt …]\nweiter", False, gh),
                                 ("Wert-Anfang am Ende", 'x "api_key": "pLIix6ME', True, "pLIix6ME"),
                                 ("--token am Ende", "tool --token=Zk81jd", True, "Zk81jd")):
        out, n = G.schnitt(txt, ende)
        ok(f"schnitt: {name}", weg not in out and n == 1 and "[GEHEIM:schnitt]" in out and cl.schnitt(txt, ende) == (out, n), out)
    out, n = G.schnitt("x" * 50 + gh, True)
    ok("schnitt: Token-Anfang ohne Wortgrenze davor (xxxghp_...)", gh not in out and n == 1, out)
    out, n = G.schnitt("Wert [GEHEIM:wert]\n[… 3 Zeichen gekürzt …]\nweiter", False)
    ok("schnitt: Marke an der Kante bleibt (keine Marke in der Marke)", n == 0 and "[GEHEIM:[" not in out, out)
    # --- Unicode: Zeichen ohne Breite nur zwischen ASCII entfernt, Vollbreite --------------------------------------------
    for t_ in ("Familie \U0001F468\u200d\U0001F469\u200d\U0001F467 und \U0001F3F3\ufe0f\u200d\U0001F308", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",
               "a\u00a0b", "\uff46\uff55\uff4c\uff4c"):
        ok(f"Unicode bleibt: {t_!r}", G.schwaerzen(t_) == (t_, 0), G.schwaerzen(t_))
    gh2 = "gh" + "p_" + "Zq7" * 12
    out, n = G.schwaerzen("x " + gh2[:6] + "\u200b" + gh2[6:] + " y")
    ok("Zeichen ohne Breite im Token entfernt, Token geschwaerzt", "[GEHEIM:github]" in out and n == 1, out)
    out, n = G.schwaerzen("\uff50\uff41\uff53\uff53\uff57\uff4f\uff52\uff44=Tr0" + "ub4dor&3xQ")
    ok("Vollbreite-Name (password=) geschwaerzt", "ub4dor" not in out and n >= 1 and cl.schwaerzen(out) == (out, 0), out)
    out, n = G.schnitt("ganz normaler Text ohne Schnitt mit sk-", True)
    ok("schnitt: kurzer Rest und Text ohne Marke bleiben", n == 0 and G.schnitt("api_key: x\nweiter")[1] == 0, out)
    # --- bekannte Werte -----------------------------------------------------------------------------------------------
    w = "Bk" + secrets.token_hex(10) + "/+=&"
    txt = f"a {w} b {quote(w, safe='')} c"
    out, n = G.schwaerzen(txt, bekannte=(w,))
    ok("bekannter Wert roh und URL-kodiert weg", w not in out and quote(w, safe="") not in out and out.count("[GEHEIM:bekannt]") == 2
       and n == 2, out)
    import base64
    b64 = base64.b64encode(w.encode()).decode().rstrip("=")
    out, n = G.schwaerzen("x " + b64 + " y", bekannte=(w,))
    ok("bekannter Wert Base64-kodiert weg", b64 not in out, out)
    out, n = G.schwaerzen("kurz abc", bekannte=("abc",))
    ok("bekannte Werte unter 8 Zeichen bleiben (Fliesstext)", out == "kurz abc" and n == 0)
    U, U2 = "arch-geheim-" + secrets.token_hex(3), "arch-geheim2-" + secrets.token_hex(3)
    alt = auth.settings(fresh=True).get("ai_embed", {}).get("api_key") or ""
    emb = "Emb" + secrets.token_hex(12)
    imm, imm2 = "Imm" + secrets.token_hex(12), "Imx" + secrets.token_hex(12)
    envk = "Env" + secrets.token_hex(12)
    os.environ["ARCHIV_TEST_API_TOKEN"] = envk
    try:
        auth.save_setting("ai_embed", dict(auth.settings(fresh=True).get("ai_embed", {}), api_key=emb))
        from saga.calendars import _cal_fernet
        with db.connect() as c, c:
            for u, k in ((U, imm), (U2, imm2)):
                c.execute("INSERT INTO immich_key (uid, secret, name, created, base_url) VALUES (?,?,?,?,?)",
                          (u, _cal_fernet().encrypt(k.encode()).decode(), "t", time.time(), "http://127.0.0.1:1"))
        G.vergessen()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            bw = G.bekannte_werte(U)
            ADM = "hk-test-b"
            admin(ADM, True)
            bwa = G.bekannte_werte(ADM)
            admin(ADM, False)
            bwb = G.bekannte_werte(ADM)
        ok("bekannte_werte Nicht-Admin: KEINE Server-Werte (SECRET_FIELDS, Umgebung) - kein Orakel", emb not in bw and envk not in bw)
        ok("bekannte_werte Admin: SECRET_FIELDS (ai_embed.api_key) und Umgebungsvariable", emb in bwa and envk in bwa)
        ok("bekannte_werte: Admin-Recht entzogen -> wieder ohne Server-Werte", emb not in bwb and envk not in bwb)
        ok("bekannte_werte: eigener Immich-Schluessel", imm in bw)
        ok("bekannte_werte: nicht der Schluessel eines anderen Kontos", imm2 not in bw and imm2 not in bwa)
        out, n = G.schwaerzen(f"curl -H 'x-immich: {imm}' und {emb}", bekannte=bw)
        ok("Nicht-Admin: eigener Wert geschwaerzt, Server-Wert bleibt (zaehlt nicht)", imm not in out and emb in out and n == 1, out)
        out, n = G.schwaerzen(f"und {emb}", bekannte=bwa)
        ok("Admin: Server-Wert geschwaerzt", emb not in out and "[GEHEIM:bekannt]" in out and n == 1, out)
        ok("nichts davon im Log", all(x not in buf.getvalue() for x in (emb, imm, envk)), buf.getvalue()[:200])
        ok("bekannte_werte: zwischengespeichert (gleiches Tupel)", G.bekannte_werte(U) is G.bekannte_werte(U))
    finally:
        admin("hk-test-b", False)
        os.environ.pop("ARCHIV_TEST_API_TOKEN", None)
        auth.save_setting("ai_embed", dict(auth.settings(fresh=True).get("ai_embed", {}), api_key=alt), clear=("api_key",) if not alt else ())
        with db.connect() as c, c:
            c.execute("DELETE FROM immich_key WHERE uid IN (?, ?)", (U, U2))
        G.vergessen()
    # --- Laufzeit -------------------------------------------------------------------------------------------------------
    gross = ("Zeile mit normalem Text und einem Pfad /srv/x/y.py und Zahl 12345\n" * 2500)[:200_000]
    t0 = time.perf_counter()
    out, n = G.schwaerzen(gross, bekannte=tuple("W" + secrets.token_hex(8) for _ in range(40)))
    dt = time.perf_counter() - t0
    ok(f"200 KB Text in {dt * 1000:.0f} ms (< 1000), unveraendert", dt < 1.0 and out == gross and n == 0, n)
    w_ = G.schwaerzen("\uff21\uff0b\uff22\uff1d\uff23\uff01 x\u00ady")
    ok("3986 weiches Trennzeichen + Vollbreite: sichtbarer Text bleibt Vollbreite, nur das Trennzeichen geht (Codex 15 B1)",
       w_ == ("\uff21\uff0b\uff22\uff1d\uff23\uff01 xy", 0), w_)
    for name, x in (("lange Bezeichner mit token", "x_token_y-" * 20000), ("Woerter mit token", "x_token_y- " * 20000),
                    ("password am Stueck", "password" * 25000), ("viele key=", "key=" * 50000), ("viele a:b@", "a:b@" * 50000),
                    ("viele Kopfzeilen", "Authorization: " * 13000), ("mysql langer Befehl", "mysql " + "x " * 99000),
                    ("viele password=", "password=" * 22000), ("viele \"password\": \"", '"password": "' * 15000),
                    ("JSON in JSON", '\\"password\\":\\"' * 12000), ("echo ohne Ende", "echo " + "a" * 199000 + " |"),
                    ("ldap lang", "ldapsearch " + "-x " * 60000), ("Tabelle", "| pass |" * 25000),
                    ("netrc-Zeilen", "password a\n" * 18000), ("pgpass-artig", "a:1:b:c:" * 25000),
                    ("htpasswd lang", "htpasswd -b " + "a " * 99000), ("Adresse lang", "https://" + "a" * 199000 + "@"),
                    ("Codes", "recovery codes:\n" + "abcd-efgh\n" * 19000), ("Passwort ist", "passwort ist " * 15000),
                    ("auth=(", "auth=('" * 30000), ("Leerzeichen", " " * 200000), ("DB_PASS-Zeilen", "DB_PASS=x\n" * 20000),
                    # 2675 dritte Runde: Befehlsmuster je Zeile mehrfach (vorher quadratisch), Passwort-Familie bis Zeilenende
                    ("mysql x", "mysql x " * 25000), ("nmcli x", "nmcli x " * 25000), ("gpg x", "gpg x " * 34000),
                    ("ldap x", "ldap x " * 29000), ("docker login x", "docker login x " * 14000),
                    ("htpasswd x", "htpasswd x " * 19000), ("kubectl x", "kubectl x " * 20000), ("age x", "age x " * 34000),
                    ("sops x", "sops x " * 29000), ("docker exec x", "docker exec x " * 15000),
                    ("security x", "security find-generic-password x " * 6000), ("echo x |", "echo x | " * 23000),
                    ("pw : ", "pw : " * 40000), ("password is", "password is " * 17000), ("Backslashes", "\\" * 200000),
                    ("eyJ-Kette", "eyJ-" * 50000), ("sk-Kette", "sk-" * 66000 + " !"), ("YAML-Block", "password: |\n  " * 15000),
                    ("TOML", 'password = """' * 15000), ("Passwort: Zeile", "Passwort:\n" * 20000),
                    ("Vollbreite", "\uff50\uff57=" * 60000), ("Vollbreite TOML", '\uff30\uff37 = """' * 30000), ("pw= Leerzeichen", "pw=a" + " " * 199000 + "#"),
                    ("tee", "tee " * 50000), ("Umleitung", "> " * 100000), ("Pfadsegmente", "/a" * 100000),
                    ("Passwortdateien", " ~/x.pw" * 28000), ("Hex mit token", ("token " + "ab12" * 10 + " ") * 4000),
                    # 2675 vierte Runde: Saetze mit Woertern dazwischen, PIN, Zugangsdaten, "als Passwort"
                    ("Satz mit Luecke", "Passwort a b c d e f " * 10000), ("Schluessel", "Schluessel " * 19000),
                    ("pin", "pin " * 50000), ('"pin": ', '"pin": ' * 29000), ("Zugang a:", "Zugang a:" * 23000),
                    ("Login: a / ", "Login: a / " * 19000), ("nimm als", "nimm abcd " * 20000),
                    ("password is now", "password is now " * 13000), ("PASS:", "PASS: " * 34000),
                    ("offenes Anfuehrungszeichen", 'password="a ' * 17000), ("password==", "password==" * 20000),
                    ("Vollbreite mit CJK", "\uff50\uff57\uff1d\uff08\u4f8b\uff09 " * 30000),
                    # 2675 fuenfte Runde: Befehlsargumente als Klasse (Werte in Anfuehrungszeichen, offene Anfuehrungszeichen)
                    ('--password "', '--password "' * 17000), ("--a-b-c-d-password ", "--a-b-c-d-password " * 11000),
                    ('-u "a:', '-u "a:' * 34000), ("echo ... | passwd", "echo a " * 28000 + "| passwd"),
                    ("echo-Kette mit passwd", "echo a | passwd " * 13000), ("chpasswd <<< 'a:", "chpasswd <<< 'a:" * 13000),
                    ('-pass "pass:', '-pass "pass:' * 17000), ('mysql -p"', 'mysql -p"' * 22000),
                    ("wpa_passphrase a ", "wpa_passphrase a " * 12000), ('zip -P "', 'zip -P "' * 25000),
                    ("rclone obscure ", "rclone obscure " * 13000), ("redis-cli -a ", "redis-cli -a " * 15000),
                    ("--token=", "--token=" * 25000), ("Option ohne Wert", "--password\n" * 18000),
                    # 5b: Standardeingabe
                    ("echo a | sudo -S ", "echo a | sudo -S " * 12000), ("sudo -S x <<< ", "sudo -S x <<< " * 14000),
                    ("printf-Argumente | passwd", "printf 'a' " * 18000 + "| passwd"), ("sudo -S Kette", "sudo -S " * 25000),
                    ("SSHPASS=", "SSHPASS=" * 25000)):
        x = x[:200_000]
        # linear statt absolut (Last anderer Slots): bester von drei Laeufen bei 200 KB und bei 50 KB; linear ~4, quadratisch ~16
        def best(f, s_):
            t_ = 9.0
            for _ in range(3):
                t0 = time.process_time()
                f(s_)
                t_ = min(t_, time.process_time() - t0)
            return t_

        def quelle(s_):
            G.sensible_quelle(s_)
            G.schreib_ziel("Bash", s_)
            G.schreib_ziel("Write", s_)
        werte = {}
        for k_, f_ in (("Filter", G.schwaerzen), ("Schnitt", lambda s_: G.schnitt(s_, True)), ("Quelle", quelle)):
            t2, t5 = best(f_, x), best(f_, x[:len(x) // 4 - 200] + x[-200:])     # Ende behalten (# | passwd @ am Schluss)
            werte[k_] = (t2, t2 / max(t5, 1e-4))
        lin = all(t2 <= 2.5 and (t2 < 0.03 or r_ <= 12) for t2, r_ in werte.values())
        out, n = G.schwaerzen(x)
        ok(f"pathologisch ({name}, {len(x) // 1000} KB) " + ", ".join(f"{k_} {t2 * 1000:.0f} ms x{r_:.1f}" for k_, (t2, r_) in werte.items())
           + " (linear: 200/50 KB <= 12 ab 30 ms, <= 2,5 s CPU), zweiter Lauf gleich", lin and G.schwaerzen(out) == (out, 0), werte)
    pruefung_matrix(cl)
    print(f"\nArchiv-Geheimnisfilter {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
