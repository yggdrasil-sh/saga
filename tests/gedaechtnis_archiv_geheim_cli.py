"""Geheimnisfilter: Befehlszeilen, Cookie, YAML-Block, TOTP (3992, 3419; saga/memory_geheim.py, docs/MEMORY.md 15.3).

Korpus mit erfundenen Werten in drei Maskierungsstufen: roh, als JSON-Text (\\" und \\n) und zweimal verpackt (\\\\\\").
Je positivem Fall ist die Ausgabe EXAKT vorgegeben (Eingabe, nur die Werte durch eine Marke ersetzt) - damit geht ausserhalb
der Fundstelle kein Zeichen verloren. Negative Faelle bleiben unveraendert. Dazu: Claude-Code-JSONL und claude.ai-Export
durch die Zerleger des Clients, Idempotenz ueber drei Laeufe, Client gleich Server, Zufalls-Fuzz (keine Zeichen erfunden
oder verschoben) und Wachstums-Fuzz (lineare Laufzeit).
Laeuft ohne Server und Datenbank: python3 tests/gedaechtnis_archiv_geheim_cli.py"""
import importlib.util
import json
import os
import random
import re
import subprocess
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from saga import memory_geheim as G  # noqa: E402

CLIENT = os.path.join(HERE, "..", "tools", "claude-code", "saga_archiv.py")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    if not c:
        print("FAIL", n, str(info)[:400], flush=True)


def lade(pfad, name):
    sys.path.insert(0, os.path.dirname(pfad))
    sp = importlib.util.spec_from_file_location(name, pfad)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


MARKE = re.compile(r"\[GEHEIM:[a-z]+\]")
A, B, C = "Farn8Kiesel", "Moos37Wald", "Birke9Stein"          # erfundene Werte, gemischt
WERTE = {"a": A, "b": B, "c": C, "t": "ABCDEFGH234567XY", "u": "KIESELFARNWALD82", "v": "KIES ELFA RN82 WALD",
         "w": "EFGH 2345 67XY"}
ZEICHEN = {k: "§" for k in WERTE}


def soll_text(t):
    """Erwartete Ausgabe: zwei Werte am Stueck ({a}/{b}, "{a} {b}") sind EIN Wert."""
    return t.replace("{a}/{b}", "{a}").replace("{a} {b}", "{a}").format(**ZEICHEN)

# (name, text mit {a} {b} {c} fuer die Werte, Stufen) - Stufen: welche Maskierungsstufen die Erwartung exakt erfuellen
ALLE = (0, 1, 2)
POSITIV = [
    # --- 3992: curl -u mit E-Mail als Benutzer ---
    ("curl -u E-Mail", "curl -u eva@example.invalid:{a} https://x.invalid/api", ALLE),
    ("curl -u E-Mail, / im Passwort", "curl -u eva@example.invalid:{a}/{b} https://e.invalid", ALLE),
    ("curl -u E-Mail am Ende", "curl https://e.invalid -u eva@example.invalid:{a}", ALLE),
    ("curl -u E-Mail in Anfuehrungszeichen", 'curl -u "eva@example.invalid:{a} {b}" https://e.invalid', ALLE),
    ("curl --user= E-Mail", "curl --user=eva@example.invalid:{a} https://e.invalid", ALLE),
    ("curl -su E-Mail", "curl -su eva@example.invalid:{a} https://e.invalid", ALLE),
    ("curl -u E-Mail nach Zeilenfortsetzung", "curl -sS \\\n  -u eva@example.invalid:{a} \\\n  https://e.invalid", ALLE),
    ("curl --oauth2-bearer", "curl --oauth2-bearer {a} https://e.invalid", ALLE),
    # --- 3992: Cookie, YAML, TOTP ---
    ("TOTP-Seed", "TOTP-Seed: {t}", ALLE),
    ("TOTP-Seed in Anfuehrungszeichen", 'TOTP-Seed: "{u}"', ALLE),
    ("2FA-Secret Gruppen", "2FA-Secret: {v} und weiter im Satz", ALLE),
    ("TOTP-Secret Gruppen in JSON", '{{"message":"TOTP-Secret: {v}","status":"ok"}}', (0,)),
    ("TOTP ohne Anfuehrungszeichen", "TOTP-Secret: {w}", ALLE),
    ("Passwort: naechste Zeile mit CRLF", "Passwort:\r\n  {a}\r\n", (0,)),
    # --- 3419: sudo, Heredoc, Gruppen, yes, Fortsetzung ---
    ("sudo -u vor -S", "echo {a} | sudo -u postgres -S psql", ALLE),
    ("sudo -p '' -S", "echo {a} | sudo -p '' -S id", ALLE),
    ("sudo --user= -k -S", "printf '%s\\n' {a} | sudo --user=root -k -S id", ALLE),
    ("ssh host sudo -S", "echo {a} | ssh host sudo -g adm -S id", ALLE),
    ("Zeilenfortsetzung vor |", "echo {a} \\\n  | sudo -u root -S id", ALLE),
    ("yes | passwd", "yes {a} | passwd bob", ALLE),
    ("Heredoc an sudo -S", "sudo -S ls /root <<EOF\n{a}\nEOF\necho fertig", ALLE),
    ("Heredoc cat | sudo -S", "cat <<'EOF' | sudo -S id\n{a}\nEOF", ALLE),
    ("Heredoc passwd zweimal", "passwd bob <<EOF\n{a}\n{a}\nEOF", ALLE),
    ("Heredoc chpasswd", "chpasswd <<EOF\nbob:{a}\neva:{b}\nEOF", ALLE),
    ("Here-String sudo -u -S", "sudo -u postgres -S psql <<< '{a}'", ALLE),
    ("Here-String gh --with-token", "gh auth login --with-token <<< {a}", ALLE),
    ("Prozessersetzung", "restic -r /srv/r --password-file <(echo {a}) snapshots", ALLE),
    # --- 3419: Kurzoptionen ---
    ("ssh-keygen -N", 'ssh-keygen -t ed25519 -f k -N {a}', ALLE),
    ("ssh-keygen -P -N", 'ssh-keygen -p -f k -P "{a}" -N "{b}"', ALLE),
    ("ipmitool -P", "ipmitool -I lanplus -H bmc -U admin -P {a} power status", ALLE),
    ("racadm -p", "racadm -r bmc -u root -p {a} getsysinfo", ALLE),
    ("snmpwalk -c", "snmpwalk -v2c -c {a} switch.invalid", ALLE),
    ("snmpget -A -X", "snmpget -v3 -l authPriv -u bob -a SHA -A {a} -x AES -X {b} host oid", ALLE),
    ("keytool -storepass -keypass", "keytool -list -keystore k.jks -storepass {a} -keypass {b}", ALLE),
    ("keytool -srcstorepass", "keytool -importkeystore -srcstorepass {a} -deststorepass {b}", ALLE),
    ("valkey-cli -a", "valkey-cli -h db -a {a} ping", ALLE),
    ("lftp -u", "lftp -u bob,{a} sftp://host", ALLE),
    ("http -a", "http -a bob:{a} GET https://e.invalid", ALLE),
    ("sendemail -xp", "sendemail -f a@example.invalid -xu bob -xp {a} -s smtp", ALLE),
    ("twine -p", "twine upload -u bob -p {a} dist/x.whl", ALLE),
    ("openssl -passin mit Leerzeichen", 'openssl rsa -in k.pem -passin pass:"{a} {b}" -out x', (0,)),
    ("qm --cipassword", "qm set 100 --cipassword {a} --ciuser bob", ALLE),
    # --- 3419: Positionsargumente ---
    ("rabbitmqctl add_user", "rabbitmqctl add_user bob {a}", ALLE),
    ("rabbitmqctl change_password", "sudo rabbitmqctl change_password bob '{a}' && echo ok", ALLE),
    ("mosquitto_passwd -b", "mosquitto_passwd -b /etc/mosquitto/pw.txt bob {a}", ALLE),
    ("hass change_password", "hass --script auth -c /config change_password bob {a}", ALLE),
    ("rclone config create", "rclone config create ziel sftp host h.invalid user bob pass {a} port 22", ALLE),
    ("mc alias set", "mc alias set lager https://s3.example.invalid AKEXAMPLE {a}", ALLE),
    ("vault login", "vault login {a}", ALLE),
    ("npm config set", "npm config set //registry.example.invalid/:_authToken {a}", ALLE),
    ("aws configure set", "aws configure set aws_secret_access_key {a} --profile x", ALLE),
]

NEGATIV = [
    "git push -u git@host.invalid:pfad/repo.git main", "git push -u origin main", "docker run -u 1000:1000 alpine",
    "curl -u bob https://e.invalid", "curl -u $NUTZER:$ZUGANG https://e.invalid", 'curl -u "$AUTH" https://e.invalid',
    "curl --user-agent eva@example.invalid:1 https://e.invalid",
    "sudo -u postgres psql -S db", "echo hallo | sudo -u root tee /etc/x.conf", "echo {x} | sudo tee f",
    "echo '## Titel' | sudo -u bob tee -a f", "echo hallo | grep passwort_feld", "(echo a; echo b) | sort",
    "yes y | passwd bob", "yes | apt-get install x",
    "cat <<EOF | sudo tee /etc/x\nZeile eins\nEOF", "sudo -u postgres psql <<EOF\nSELECT 1;\nEOF",
    "cat <<EOF > notiz.txt\npasswd ist ein Befehl\nEOF", 
    'ssh-keygen -t ed25519 -f k -N ""', 'ssh-keygen -p -N "$NEU" -f k', "ssh-keygen -l -f k.pub",
    "ipmitool -H bmc -U admin -I lanplus power status", "snmpwalk -v2c -c public switch.invalid",
    "keytool -list -storepass:env KS_PASS -keystore k.jks", "keytool -list -keystore k.jks",
    "ssh -p 2222 host", "http -a bob GET https://e.invalid", "lftp -u bob sftp://host",
    "twine upload -r pypi dist/*", "openssl rsa -passin file:pw.txt -in k", "openssl enc -pass env:PW -in a",
    "rabbitmqctl add_vhost test", "rabbitmqctl list_users", "rabbitmqctl add_user bob $PW",
    "mosquitto_passwd -c /etc/pw bob", "rclone config create ziel sftp host h.invalid user bob",
    "mc alias set lager https://s3.example.invalid", "mc ls lager/eimer", "vault login -method=oidc",
    "vault login -", "Die Seite vault login ist kaputt.", "npm config set registry https://registry.example.invalid/",
    "aws configure set region eu-central-1", "ansible-playbook --ask-pass site.yml", "tool --nopassword datei.txt",
    "usermod --forgotpassword bob", "TOTP-Seed: siehe unten im Handbuch",
    "Der Token-Seed im Test ist fest.",
    "- name: dienst\n  port: 8080\n",
    "Optionen: `ssh-keygen -N/-P`, `ipmitool -P`, `racadm -p` und `curl -u name@domain:…`.",
    "Befehle `rabbitmqctl add_user`, `hass … change_password`, `rclone config create … pass`, `vault login`.",
]

# YAML-Block: (name, eingabe, werte die weg muessen, Teil der unveraendert bleiben muss)
YAML = [
    ("Kommentar hinter |", "secret: | # Zugang\n  Birkenrot7\n", ["Birkenrot7"], "secret: | # Zugang\n"),
    ("Leerzeile im Block", "secret: |\n  zeile1Geheim\n\n  zeile2Geheim\nweiter: 1", ["zeile1Geheim", "zeile2Geheim"], "\nweiter: 1"),
    ("zwei Leerzeilen", "secret: |\n  z1Geheim\n\n\n  z2Geheim\nx: 1", ["z1Geheim", "z2Geheim"], "\nx: 1"),
    ("Listeneintrag", "- secret: |\n    Farn8Kiesel\n\n  name: dienst\n  port: 8080\n- name: naechster\n", ["Farn8Kiesel"],
     "\n\n  name: dienst\n  port: 8080\n- name: naechster\n"),
    ("Listeneintrag mit Kommentar", "- secret: | # Zugang\n        Farn8Kiesel\n\n      name: dienst\n      port: 8080", ["Farn8Kiesel"],
     "\n\n      name: dienst\n      port: 8080"),
    ("Einzugsziffer |2", "secret: |2\n    Farn8Kiesel\n  SchneeFarn37\nname: test\n", ["Farn8Kiesel", "SchneeFarn37"], "\nname: test\n"),
    ("Leerzeile vor dem Inhalt", "secret: | # Zugang\n\n  Farn8Kiesel\nname: x\n", ["Farn8Kiesel"], "\nname: x\n"),
    ("Listeneintrag mit |2-", "- secret: |2-\n    Farn8Kiesel\n  name: dienst\n  port: 8080\n", ["Farn8Kiesel"],
     "\n  name: dienst\n  port: 8080\n"),
]


# (name, text, Werte die weg muessen, Ende das bleibt) - alle Stufen
SICHER = [
    ("Cookie ueber Zeilenfortsetzung", 'curl -H "Cookie: lang=de; \\\nsid=Farn8Kiesel" https://example.invalid/', ["Farn8Kiesel"],
     "https://example.invalid/"),
    ("Set-Cookie in Anfuehrungszeichen", 'Set-Cookie: sid="Farn8Kiesel"; Path=/', ["Farn8Kiesel"], "; Path=/"),
    ("Cookie in Anfuehrungszeichen vor Hochkomma", "curl -H 'Cookie: sid=\"Farn8Kiesel\"' https://e.invalid", ["Farn8Kiesel"],
     "https://e.invalid"),
    # in JSON verpackt schneidet die Passwort-Familie (wie auf main) den Rest der Zeile mit ab
    ("openssl -passin in JSON", 'openssl rsa -in k.pem -passin pass:"Farn8Kiesel Moos37Wald" -out x', ["Farn8Kiesel", "Moos37Wald"],
     "openssl rsa -in k.pem -passin pass:"),
    ("TOTP hinter alter Marke", "TOTP-Secret: [GEHEIM:wert] EFGH 2345 67XY", ["EFGH", "67XY"], "TOTP-Secret: "),
    ("TOTP-Regel nimmt kein Stichwort mit", "TOTP-Seed: KIES PASS: Farn8Kiesel", ["Farn8Kiesel"], "TOTP-Seed: "),
    # die bisherige echo-Regel nimmt die schliessende Klammer mit
    ("Gruppe | passwd", "(echo Farn8Kiesel; echo Farn8Kiesel) | passwd bob", ["Farn8Kiesel"], "| passwd bob"),
]


def esc(s, stufe):
    """Stufe 0: roh; 1: in JSON verpackt; 2: zweimal verpackt (ohne die aeusseren Zeichen der JSON-Huelle zu vergessen)."""
    for i in range(stufe):
        s = json.dumps({"command" if i == 0 else "log": s}, ensure_ascii=False)
    return s


def norm(s):
    return MARKE.sub("§", s)


def korpus(cl):
    for name, t, stufen in POSITIV:
        for k in stufen:
            ein = esc(t.format(**WERTE), k)
            soll = esc(soll_text(t), k)
            if "[GEHEIM:" in t:
                soll = norm(soll)
            out, n = G.schwaerzen(ein)
            ok(f"positiv {name} Stufe {k}", norm(out) == soll and n >= 1, f"{ein!r} -> {out!r}")
            o2, n2 = G.schwaerzen(out)
            o3, n3 = G.schwaerzen(o2)
            ok(f"3 Laeufe {name} Stufe {k}", o2 == out == o3 and n2 == n3 == 0, f"{out!r} -> {o2!r}")
            ok(f"Client gleich {name} Stufe {k}", cl.schwaerzen(ein) == (out, n))
    for name, t, weg, bleibt in SICHER:
        for k in ALLE:
            out, n = G.schwaerzen(esc(t, k))
            ok(f"sicher {name} Stufe {k}", not [w for w in weg if w in out] and bleibt in out and n >= 1, out)
            ok(f"sicher 3 Laeufe {name} Stufe {k}", G.schwaerzen(out) == (out, 0), out)
            ok(f"sicher Client gleich {name} Stufe {k}", cl.schwaerzen(esc(t, k)) == (out, n))
    for t in NEGATIV:
        for k in ALLE:
            ein = esc(t, k)
            out, n = G.schwaerzen(ein)
            ok(f"negativ Stufe {k}: {t!r}", out == ein and n == 0, out)
    for name, t, weg, bleibt in YAML:
        out, n = G.schwaerzen(t)
        ok(f"YAML {name}", not [w for w in weg if w in out] and bleibt in out and n >= 1, f"{t!r} -> {out!r}")
        o2, n2 = G.schwaerzen(out)
        ok(f"YAML 3 Laeufe {name}", o2 == out and n2 == 0 and G.schwaerzen(o2) == (out, 0), o2)
        ok(f"YAML Client gleich {name}", cl.schwaerzen(t) == (out, n))


def _jsonl(befehl, ausgabe):
    z = [{"type": "user", "sessionId": "s1", "cwd": "/srv/x", "timestamp": "2026-01-01T10:00:00Z",
          "message": {"role": "user", "content": "Bitte ausfuehren: " + befehl}},
         {"type": "assistant", "timestamp": "2026-01-01T10:00:01Z", "message": {"role": "assistant", "content": [
             {"type": "text", "text": "Ich starte\n```sh\n" + befehl + "\n```"},
             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": befehl}},
             {"type": "tool_use", "id": "t2", "name": "mcp__x__run", "input": {"cmd": befehl}}]}},
         {"type": "user", "timestamp": "2026-01-01T10:00:02Z", "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "t1", "content": ausgabe},
             {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": ausgabe}]}]}}]
    return [json.dumps(x, ensure_ascii=False) for x in z]


def _cai(befehl, ausgabe):
    return {"erstellt": 1767261600.0, "nachrichten": [
        {"rolle": "nutzer", "zeit": 1767261600.0, "uuid": "u1", "teile": [{"t": "text", "text": "Bitte: " + befehl}]},
        {"rolle": "antwort", "zeit": 1767261601.0, "uuid": "u2", "teile": [
            {"t": "text", "text": "```sh\n" + befehl + "\n```"},
            {"t": "werkzeug", "id": "t1", "name": "bash_tool", "input": {"command": befehl}},
            {"t": "werkzeug", "id": "t2", "name": "run", "input": {"cmd": befehl}},
            {"t": "ergebnis", "bezug": "t1", "text": ausgabe}]}]}


def quellen(cl):
    """Claude-Code-JSONL und claude.ai-Export durch die Zerleger des Clients; die Ausgabe enthaelt die Sitzungszeile selbst
    als Text (cat auf ein Protokoll - mehrfach maskiert)."""
    faelle = [(n, t.format(**WERTE)) for n, t, st in POSITIV if st == ALLE and "[GEHEIM:" not in t]
    for name, befehl in faelle:
        roh = "\n".join(_jsonl(befehl, "ok")[1:2])          # JSONL-Zeile mit dem Befehl (Stufe 1) als Werkzeugausgabe
        for art, paare in (("JSONL", cl.zerlegen(_jsonl(befehl, roh))[1]), ("claude.ai", cl.chat_paare(_cai(befehl, roh))[1])):
            alles = json.dumps(paare, ensure_ascii=False)
            rest = [w for w in (A, B) if w in alles]
            ok(f"{art}: {name} - kein Wert bleibt", paare and not rest, alles[:600])
    harmlos = "git push -u git@host.invalid:pfad/repo.git main && sudo -u postgres psql -c 'select 1'"
    p1 = cl.zerlegen(_jsonl(harmlos, "ok"))
    p2 = cl.chat_paare(_cai(harmlos, "ok"))
    ok("JSONL: harmloser Befehl unveraendert", p1[0]["geschwaerzt"] == 0 and "[GEHEIM:" not in json.dumps(p1[1]), p1)
    ok("claude.ai: harmloser Befehl unveraendert", p2[0]["geschwaerzt"] == 0 and "[GEHEIM:" not in json.dumps(p2[1]), p2)


BAUSTEINE = ["echo ", "printf ", "yes ", "sudo ", "-S ", "-u ", "bob ", "| ", "; ", "&& ", "( ", ") ", "<<EOF", "<<< ", "<(",
             "\n", "\\\n", "\\n", '"', "'", '\\"', "\\", " ", "curl ", "eva@example.invalid:", A + " ", "ssh-keygen ", "-N ",
             "-P ", "-p ", "vault login ", "rabbitmqctl add_user ", "keytool -storepass ", "Cookie: ", "sid=", "; ",
             "secret: |", "  ", "- ", "TOTP-Seed: ", "KIES ", "passwd ", "EOF", "rclone config create ", "pass ", "=", ":",
             "[GEHEIM:wert]", "mc alias set ", "aws configure set aws_secret_access_key "]


def nur_teile(ein, aus):
    """Alles ausserhalb der Marken steht in derselben Reihenfolge in der Eingabe (nichts erfunden oder umgestellt)."""
    pos = 0
    for teil in MARKE.split(aus):
        teil = teil.strip(" \n")
        if not teil:
            continue
        i = ein.find(teil, pos)
        if i < 0:
            return False
        pos = i + len(teil)
    return True


def fuzz():
    rnd = random.Random(3992)
    schief, ende, i = [], time.time() + float(os.environ.get("FUZZ_S", "20")), 0
    while time.time() < ende and len(schief) < 5:
        ein = "".join(rnd.choice(BAUSTEINE) for _ in range(rnd.randint(2, 40)))
        i += 1
        o1, _ = G.schwaerzen(ein)
        if not nur_teile(ein, o1):
            schief.append(("Zeichen verschoben", ein, o1))
            continue
        for _lauf in range(5):
            o2, n2 = G.schwaerzen(o1)
            if o2 == o1 and not n2:
                break
            o1 = o2
        else:
            schief.append(("kommt nicht zur Ruhe", ein, o1))
    ok(f"Zufalls-Fuzz {i} Eingaben: nur Fundstellen ersetzt, nach wenigen Laeufen stabil", not schief, schief[:3])
    print(f"Fuzz: {i} Eingaben")


def laufzeit():
    """Wachstum: 200 KB gegen 50 KB, linear ~4, quadratisch ~16 (bester von drei Laeufen)."""
    muster = ["echo x | ", "echo " + "a " * 20 + "| sudo -S ", "sudo -u a ", "sudo -S <<EOF\n", "(echo a; ", "curl -u ",
              'curl -u "', "curl " + "-x " * 50, "vault login ", "rclone config create a b ", "rabbitmqctl add_user ",
              "keytool -a ", "http ", "cat <<EOF | ", "yes a | ", "<(echo a) ", "passwd <<< ", "-N '", "ssh-keygen -N ",
              "Cookie: a=\"", "Cookie: a; \\\n", "secret: |\n\n", "secret: |\n  x\n\n", "- secret: |2\n", "TOTP-Seed: ABCD ",
              "mc alias set a b c ", "curl \\\n", "echo \\\"", "--password", "--cipassword ", "npm config set ", "lftp -u a,"]
    rnd = random.Random(419)
    muster += ["".join(rnd.choice(BAUSTEINE) for _ in range(rnd.randint(1, 6))) for _ in range(40)]
    schlecht, hoechst = [], 0.0
    for m in muster:
        gross = (m * (200_000 // len(m) + 1))[:200_000]

        def best(s_):
            t_ = 99.0
            for _ in range(3):
                t0 = time.perf_counter()
                G.schwaerzen(s_)
                t_ = min(t_, time.perf_counter() - t0)
            return t_
        t2, t5 = best(gross), best(gross[:50_000])
        hoechst = max(hoechst, t2)
        if t2 > 1.5 or (t2 > 0.05 and t2 / max(t5, 1e-4) > 9):
            schlecht.append((m, round(t2, 3), round(t2 / max(t5, 1e-4), 1)))
    # sensible Quelle (3992 M4: "credentials" am Stueck war quadratisch)
    for m in ("credentials", "secret.", "passwd"):
        x = "a/" + (m * (200_000 // len(m)))[:200_000] + "!"
        t0 = time.perf_counter()
        G.sensible_quelle(x)
        dt = time.perf_counter() - t0
        ok(f"linear: sensible_quelle {m!r} 200 KB in {dt * 1000:.0f} ms", dt < 1.0, dt)
    ok(f"linear: {len(muster)} Muster, 200 KB hoechstens {hoechst * 1000:.0f} ms", not schlecht, schlecht)
    print(f"Laufzeit: {len(muster)} Muster, hoechstens {hoechst * 1000:.0f} ms bei 200 KB")


V4_COMMIT = "f40a672c"           # Filterversion 4 (Stand vor 3992/3419), eingefroren ueber git


def lade_v4():
    q = subprocess.check_output(["git", "-c", "safe.directory=*", "-C", os.path.join(HERE, ".."), "show",
                                 V4_COMMIT + ":saga/memory_geheim.py"])
    m = types.ModuleType("memory_geheim_v4")
    exec(compile(q, "memory_geheim_v4", "exec"), m.__dict__)
    return m


def rueckschritte(cl):
    """Pruefer-Funde nach v5: je Fund ein Fall."""
    for n_ in (10, 200, 201, 1000):
        pf = "cat /srv/x/" + "a" * n_ + "credentials.json"
        ok(f"langer Dateiname mit credentials ({n_}) ist sensible Quelle", G.sensible_quelle(pf) and cl.sensible_quelle(pf), n_)
    totp = 'TOTP-Secret: "IRSW 232X MVZH IRDF NVXV OZLS OQ"'
    for k in ALLE:
        out, _ = G.schwaerzen(esc(totp, k))
        ok(f"TOTP in Anfuehrungszeichen, ungerade Gruppen Stufe {k}: nichts bleibt", not re.search(r"IRSW|NVXV|OZLS|OQ", out), out)

    def dauer(t):
        best = 99.0
        for _ in range(3):
            t0 = time.perf_counter()
            G.schwaerzen(t)
            best = min(best, time.perf_counter() - t0)
        return best
    for name, mache in (("Cookie + Leerzeichen + Marke", lambda n_: 'Cookie:' + " " * n_ + 'sid="[GEHEIM:wert]"'),
                        ("Cookie + Leerzeichen + Wert", lambda n_: 'Cookie:' + " " * n_ + 'sid="Farn8Kiesel"'),
                        ("Cookie + Leerzeichen", lambda n_: 'Set-Cookie :' + " \t" * n_ + 'x')):
        t4, t16 = dauer(mache(4000)), dauer(mache(64000))
        ok(f"linear: {name}: 64000 in {t16 * 1000:.0f} ms", t16 < 0.3 and (t16 < 0.02 or t16 / max(t4, 1e-4) < 40), (t4, t16))
    for einzug in (1, 2, 3, 4, 6):
        for kopf in ("- password: |2", "- password: |", "  - secret: >2-", "- password: |2 # Zugang", "password: |4"):
            tiefe = len(kopf) - len(kopf.lstrip()) + einzug
            t = f"{kopf}\n{' ' * tiefe}Farn8Kiesel\n{' ' * tiefe}Moos37Wald\n"
            out, _ = G.schwaerzen(t)
            ok(f"YAML {kopf!r} Einzug {einzug}: Inhalt weg", "Farn8Kiesel" not in out and "Moos37Wald" not in out, repr(out))
    for t in ("vault login Farn8Kiesel|cat", "vault login Farn8Kiesel;ls", "vault login Farn8Kiesel&&ls -l",
              "vault login Farn8Kiesel>aus.txt", "rclone obscure x; vault login Farn8Kiesel|tee a:b"):
        for k in ALLE:
            o1 = G.schwaerzen(esc(t, k))[0]
            rest = t.split("Farn8Kiesel")[1]
            ok(f"strikt idempotent Stufe {k}: {t!r}", "Farn8Kiesel" not in o1 and G.schwaerzen(o1) == (o1, 0) and rest.split()[0] in o1, o1)

    # 2. Pruefung: was die alten Muster entfernen, darf keine neue Regel zerschneiden - roh und in JSON
    faelle = [("TOTP_SECRET: 8F3K/aB9xQz7Lm2Nw==", ["8F3K", "aB9x", "Lm2Nw"]),
              ("TOTP_SECRET: 8F3K_aB9x+Qz7-Lm2Nw==", ["8F3K", "aB9x", "Qz7", "Lm2Nw"]),
              ("TOTP_SECRET: 8F3K-aB9xQz7Lm2Nw", ["8F3K", "aB9x"]),
              ("TOTP_SECRET: 8F3K+aB9xQz7Lm2Nw", ["8F3K", "aB9x"]),
              ("TOTP_SECRET=IRSWQ232XNVXVZ\nDB_PASSWORD=Farn8Kiesel\nAPI_TOKEN=Moos37Wald", ["IRSWQ", "Farn8", "Moos37"]),
              ('TOTP-Secret: "IRSW 232X MVZH IRDF NVXV OZLS OQ"', ["IRSW", "232X", "NVXV", "OZLS", "OQ"]),
              ("- password: |\n  Farn8Kiesel\n  Moos37Wald\n", ["Farn8", "Moos37"]),
              ("curl --cipassword (Passwort: Farn8Kiesel)", ["Farn8"]),
              ("qm set 1 --dbpassword Kennwort: Moos37Wald", ["Moos37"])]
    for t, teile in faelle:
        for k in ALLE:
            out = G.schwaerzen(esc(t, k))[0]
            ok(f"alte Muster unversehrt Stufe {k}: {t!r}", not any(w in out for w in teile), out)
    for t in ("vault login [GEHEIM:wert]`,", "vault login [GEHEIM:wert]`, danach", "`vault login [GEHEIM:wert]`, `ls`",
              "Login [GEHEIM:wert]`,"):
        for k in ALLE:
            e_ = esc(t, k)
            ok(f"Marke bleibt Stufe {k}: {t!r}", G.schwaerzen(e_) == (e_, 0), G.schwaerzen(e_)[0])
    # Codex 2: Wert ohne ASCII-Buchstaben direkt hinter einer Marke ist kein Satzzeichen
    aws = "AKIA" + "A" * 16
    for wert in ("\u51ac\u65e5\u6a59\u5b50", "\u043f\u0430\u0440\u043e\u043b\u044c", "\u00c4\u00d6\u00dc\u00df", "++//==++", "\U0001f98a\U0001f319\U0001f98a", "%%##++"):
        out = G.schwaerzen(f"curl -u '{aws}:{wert}' https://example.invalid")[0]
        ok(f"Wert ohne ASCII hinter einer Marke faellt ({ascii(wert)})", wert not in out, out)
    # Codex 2: an der Laengengrenze des Zerlegers nie einen halben Wert ersetzen (der Server erkennt ihn sonst nicht mehr)
    halb = []
    for mitte in ("", "\\", "\\ ", "&", "`", "\\$", "\\\""):
        wert = f"Farn8Kiesel{mitte}Moos37Wald"
        for n in range(380, 520):
            for opt in ("-u eva@example.invalid:", "--oauth2-bearer "):
                out = G.schwaerzen(f"curl https://example.invalid/{'a' * n} {opt}{wert}")[0]
                if ("Moos37Wald" in out and wert not in out) or G.schwaerzen(out)[0] != out:
                    halb.append((n, opt, mitte, out[-60:]))
    ok("Laengengrenze: Wert ganz oder gar nicht ersetzt, zweiter Lauf gleich", not halb, halb[:3])
    lang = "Farn8Kiesel" * 40
    out = G.schwaerzen("Cookie: theme=x; \\\nlang=" + lang)[0]
    ok("Cookie-Fortsetzung: ueberlanger Wert ganz oder gar nicht", lang in out or "Farn8" not in out, out[-80:])
    out = G.schwaerzen("Cookie: theme=x; \\\nlang=de\nurl?xlang=deutsch lang=deutsch")[0]
    ok("Cookie-Fortsetzung: aehnliche Namen und laengere Werte bleiben", out.endswith("url?xlang=deutsch lang=deutsch"), out)
    for muster in ("curl `", "curl`", "`curl ", "x`curl -u "):
        t = muster * (200_000 // len(muster))
        ok(f"Laufzeit {muster!r} bei 200 KB unter 1 s", dauer(t) < 1.0, dauer(t))


GEHEIM_TEILE = ["Farn8Kiesel", "Moos37Wald", "IRSWQ", "NVXVZ", "QJ7K", "\u51ac\u65e5\u6a59", "\u043f\u0430\u0440\u043e\u043b\u044c"]
DIFF_BAUSTEINE = [
    "Farn8Kiesel", "Moos37Wald", "\u51ac\u65e5\u6a59", "\u043f\u0430\u0440\u043e\u043b\u044c", "AKIA" + "A" * 16, "b" * 470, "IRSWQ 232X ", "NVXVZ OZLS ", "QJ7K", " QJ7K\"", "TOTP-Secret: ", "TOTP-Seed: ", "2FA-Key: ",
    "OTP secret: ", "Cookie: ", "Set-Cookie:", "sid=", "; ", "sid=\"", "password: ", "Passwort:\r\n", "Passwort:\n", "PASS: ",
    "token=", "secret: ", "--cipassword ", "--password ", "- password: |2", "key: |", "secret: >", "\n", "\r\n", "  ", "    ",
    " " * 40, "a" * 210, "credentials", ".json", "cat /srv/", "\"", "'", "\\\"", "\\n", "\\", " \\\n", "[GEHEIM:wert]",
    "[GEHEIM:header]", "|", "&&", "(", ")", "echo ", "| sudo -S id", "curl -u ", "eva@example.invalid:", "bob:", "vault login ",
    "Login: ", "Zugang ", "Passwort ist ", "Authorization: Bearer ", "mysql -p", "keytool -storepass ", "ssh-keygen -N ",
    "openssl -passin pass:", "<<EOF\n", "TOTP_SECRET: ", "/aB9xQz7Lm2Nw==", "DB_PASSWORD=", "API_TOKEN=", "`", "`, ",
    "(Passwort: ", "--dbpassword Kennwort: ", "_", "+", "-", "EOF", "#", " ", " ", "- ", "=", ":", ",", "{", "}", "https://", "@"]
def differenz(v4):
    """v5 laesst nie einen Wert stehen, den v4 entfernt; bleibt beim zweiten Lauf stabil.

    Strikte Idempotenz gilt fuer den Korpus oben. Bei Zufallssalat gibt es Ausnahmen, in denen der ZWEITE Lauf noch etwas
    dazu schwaerzt (nie etwas freigibt): eine ersetzte Stelle klebt an der naechsten Option (X--passwd y, /Passwort:K), offene
    Anfuehrungszeichen bei echo ... | sudo -S bzw. openssl pass:, oder schon vorher angeklebte Marken. Geprueft wird deshalb:
    der zweite Lauf gibt nichts frei und der dritte aendert nichts mehr."""
    rnd = random.Random(39920)
    weniger, unstabil, nachzug, geerbt, quellen_, i = [], [], [], 0, [], 0
    ende = time.time() + float(os.environ.get("FUZZ_S", "20"))
    while time.time() < ende:
        ein = "".join(rnd.choice(DIFF_BAUSTEINE) for _ in range(rnd.randint(2, 24)))
        if rnd.random() < 0.3:
            ein = esc(ein, rnd.choice((1, 2)))
        i += 1
        a, b = v4.schwaerzen(ein)[0], G.schwaerzen(ein)[0]
        if any(b.count(w) > a.count(w) for w in GEHEIM_TEILE):
            weniger.append((ein, a, b))
        zwei = G.schwaerzen(b)[0]
        if zwei != b:
            if v4.schwaerzen(a)[0] != a:
                geerbt += 1
            else:
                nachzug.append((ein, b, zwei))
                if any(zwei.count(w) > b.count(w) for w in GEHEIM_TEILE) or G.schwaerzen(zwei)[0] != zwei:
                    unstabil.append((ein, b, zwei))
        if v4.sensible_quelle(ein) and not G.sensible_quelle(ein):
            quellen_.append(ein)
    kurz = lambda x: sorted(x, key=lambda y: len(y[0]))[:3]
    ok(f"v4/v5 {i} Eingaben: v5 laesst nichts stehen, was v4 entfernt ({len(weniger)})", not weniger, kurz(weniger))
    ok(f"zweiter Lauf gibt nichts frei, dritter aendert nichts ({len(unstabil)}; von v4 geerbt {geerbt})", not unstabil, kurz(unstabil))
    ok("sensible Quelle: alles von v4 bleibt sensibel", not quellen_, sorted(quellen_, key=len)[:3])
    print(f"Differenz: {i} Eingaben, weniger {len(weniger)}, Nachzug im zweiten Lauf {len(nachzug)}, davon unzulaessig {len(unstabil)}, von v4 geerbt {geerbt}")


def main():
    cl = lade(CLIENT, "saga_archiv_cli")
    korpus(cl)
    rueckschritte(cl)
    differenz(lade_v4())
    quellen(cl)
    fuzz()
    laufzeit()
    print(f"\nArchiv-Geheimnisfilter Befehlszeilen {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    print("Serverfehler: 0")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
