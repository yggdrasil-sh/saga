"""LDAP-Konten: ein falsches Passwort zaehlt als Fehlversuch (Bremse je Konto und Adresse), eine Stoerung von
Verzeichnis oder Dienstkonto zaehlt niemandem. Mit und ohne StartTLS. Wegwerf-Konten st-lp*, raeumt auf.
Umgebung wie sso_ldap.py (Art sso: LDAP-Attrappe ldap.test, HK_LDAP_ADMIN_PW)."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ldap3 import Connection, Server
import auth
from db import connect
from standalone import AD, Client, login, main_client, res

BASE_DN = "dc=example,dc=org"
LPW = "Ldap-Passwort-789"
FALSCH = "Benutzername oder Passwort falsch"
GESTOERT = "Verzeichnisdienst (LDAP) gerade nicht erreichbar"
GEBREMST = "Zu viele Fehlversuche"


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info == "" else f"-> {str(info)[:300]}", flush=True)


def seed():
    c = Connection(Server("ldap://ldap.test", connect_timeout=5), f"cn=admin,{BASE_DN}", os.environ["HK_LDAP_ADMIN_PW"], auto_bind=True)
    c.add(f"ou=people,{BASE_DN}", "organizationalUnit")
    for u in ("st-lp1", "st-lp2"):
        c.delete(f"uid={u},ou=people,{BASE_DN}")
        assert c.add(f"uid={u},ou=people,{BASE_DN}", "inetOrgPerson", {"cn": u, "sn": u, "userPassword": LPW}), c.result


def ex(sql, a=()):
    with connect() as c, c:
        c.execute(sql, a)


def leer():
    ex("DELETE FROM login_fail WHERE key LIKE '%st-lp%' OR key LIKE 'ip:%' OR key LIKE 'adm:%'")


def zahl(key):
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM login_fail WHERE key=?", (key,)).fetchone()[0]


def anmelden(user, pw):
    """-> (status, seite)"""
    c = main_client()
    s, _, html = c.post("/login", {"username": user, "password": pw})
    return s, html


def einstellen(**kw):
    auth.save_setting("ldap", dict(auth.settings(fresh=True)["ldap"], **kw))
    time.sleep(5.6)                                  # der Server liest die Einstellungen kurz zwischengespeichert


def ablauf(starttls):
    art = "StartTLS" if starttls else "ohne TLS"
    cfg = {"enabled": True, "preset": "openldap", "url": "ldap://ldap.test", "starttls": starttls, "verify_tls": False,
           "bind_dn": f"cn=admin,{BASE_DN}", "bind_password": os.environ["HK_LDAP_ADMIN_PW"], "user_base": f"ou=people,{BASE_DN}",
           "user_filter": "(uid={username})", "attr_username": "uid", "attr_name": "cn", "attr_mail": "mail",
           "group_mode": "memberof", "allowed_group": "", "admin_group": "", "auto_create": True, "password_login": True}
    einstellen(**cfg)
    leer()
    u, s, _ = login("st-lp1", LPW)
    ok(f"{art}: richtiges Passwort meldet an ({s})", s == 303)

    for _ in range(3):
        s, html = anmelden("st-lp1", "falsch-falsch")
    ok(f"{art}: falsches Passwort -> 401 mit der richtigen Meldung", s == 401 and FALSCH in html and GESTOERT not in html, s)
    ok(f"{art}: drei Fehlversuche gezaehlt", zahl("u:st-lp1") == 3, zahl("u:st-lp1"))
    s, html2 = anmelden("st-lp-unbekannt", "falsch-falsch")
    ok(f"{art}: unbekannter Name bekommt dieselbe Meldung", s == 401 and FALSCH in html2, s)
    s, _ = anmelden("st-lp1", LPW)
    ok(f"{art}: richtig danach -> angemeldet, Zaehler leer", s == 303 and zahl("u:st-lp1") == 0, (s, zahl("u:st-lp1")))

    for _ in range(auth.FREE_USER_IP):
        anmelden("st-lp1", "falsch-falsch")
    s, html = anmelden("st-lp1", "falsch-falsch")
    ok(f"{art}: nach {auth.FREE_USER_IP} Fehlversuchen greift die Bremse", GEBREMST in html and zahl("u:st-lp1") == auth.FREE_USER_IP,
       zahl("u:st-lp1"))
    s, html = anmelden("st-lp1", LPW)
    ok(f"{art}: auch das richtige Passwort wartet", s != 303 and GEBREMST in html, s)
    s, _ = anmelden("st-lp2", LPW)
    ok(f"{art}: ein anderes Konto ist nicht betroffen", s == 303, s)
    leer()

    # --- Grenze je Adresse: LDAP-Konten zaehlen dort mit (je Name unter der Bremse je Konto)
    for i in range(auth.FREE_IP):
        anmelden(("st-lp1", "st-lp2")[i % 2] if i < 12 else f"st-lp-x{i}", "falsch-falsch")
    s, html = anmelden("st-lp-anderer", "falsch-falsch")
    ok(f"{art}: die Grenze je Adresse greift", GEBREMST in html, s)
    leer()

    # --- Verwaltung und "Passwort bestaetigen"
    ex("UPDATE users SET is_admin=1 WHERE username='st-lp1'")
    a = Client(AD)
    s, _, html = a.post("/login", {"username": "st-lp1", "password": "falsch-falsch"})
    ok(f"{art}: Verwaltung zaehlt getrennt", s == 401 and FALSCH in html and zahl("adm:u:st-lp1") == 1, (s, zahl("adm:u:st-lp1")))
    ok(f"{art}: Verwaltung nimmt das richtige Passwort", a.post("/login", {"username": "st-lp1", "password": LPW})[0] == 303
       and zahl("adm:u:st-lp1") == 0)
    u, s, _ = login("st-lp1", LPW)
    r = u.api("POST", "/api/chat/reauth", {"password": "falsch-falsch"})
    ok(f"{art}: Bestaetigen mit falschem Passwort zaehlt ({r[0]})", r[0] >= 400 and zahl("u:st-lp1") == 1, (r, zahl("u:st-lp1")))
    r = u.api("POST", "/api/chat/reauth", {"password": LPW})
    ok(f"{art}: Bestaetigen mit richtigem Passwort ({r[0]}), Zaehler leer", r[0] == 200 and zahl("u:st-lp1") == 0, (r, zahl("u:st-lp1")))
    ex("UPDATE users SET is_admin=0 WHERE username='st-lp1'")
    leer()

    # --- Stoerungen zaehlen niemandem
    for titel, stoerung in (("Dienstkonto abgelehnt", {"bind_password": "falsch"}), ("Server weg", {"url": "ldap://127.0.0.1:1"})):
        einstellen(**dict(cfg, **stoerung))
        s, html = anmelden("st-lp1", LPW)
        ok(f"{art}: {titel} -> Verzeichnis-Meldung, kein Fehlversuch",
           s == 401 and GESTOERT in html and zahl("u:st-lp1") == 0 and zahl("u:st-lp2") == 0, (s, zahl("u:st-lp1")))
    einstellen(**cfg)


def aufraeumen():
    leer()
    ex("DELETE FROM user_kv WHERE uid LIKE 'st-lp%'")
    ex("DELETE FROM users WHERE username LIKE 'st-lp%'")


def main():
    seed()
    aufraeumen()
    vorher = auth.settings(fresh=True)["ldap"]
    try:
        for starttls in (False, True):
            ablauf(starttls)
    finally:
        auth.save_setting("ldap", vorher)
        aufraeumen()


if __name__ == "__main__":
    main()
    print(f"\n{sum(res)}/{len(res)} bestanden")
    print("ALLES GRUEN" if all(res) else "FEHLER")
    sys.exit(0 if all(res) else 1)
