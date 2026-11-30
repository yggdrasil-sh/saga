"""Versionsangaben von Saga (eine Quelle: Datei VERSION im Repo bzw. im Image).

Release-Builds (main): VERSION = "2.2.0". Testing-Builds (Release Candidates, tools/rc-version.sh):
VERSION = "2.2.0-rc.7+1cc210f" (7 Commits seit dem letzten Release-Tag, Build-Kennung = Kurz-SHA) bzw.
"2.2.0-rc+1cc210f", wenn der Build keine Tags kannte. Nach SemVer gilt 2.1.0 < 2.2.0-rc.7 < 2.2.0.
"""
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(_HERE, "VERSION"), encoding="utf-8") as _f:
        _RAW = _f.read().strip() or "0.0.0-dev"
except OSError:
    _RAW = "0.0.0-dev"

# Build-Kennung (nach "+") abtrennen: VERSION bleibt eine schlichte SemVer-Angabe (fuer Apps, Foederation, User-Agent)
VERSION, _, BUILD = _RAW.partition("+")
VERSION = VERSION.strip() or "0.0.0-dev"
BUILD = re.sub(r"[^0-9A-Za-z.-]", "", BUILD)[:40]
# Zur Anzeige (Admin, run.py version): "2.2.0-rc.7 (1cc210f)" bzw. "2.2.0"
VERSION_LABEL = f"{VERSION} ({BUILD})" if BUILD else VERSION

# Schnittstelle fuer die Apps: API wird nur bei inkompatiblen Aenderungen erhoeht.
API_LEVEL = 1
# Aeltere Apps bekommen den Hinweis "bitte aktualisieren" (alles darunter kann wichtige Funktionen nicht).
MIN_APP = "1.0.0"
# 2777: erste App-Version, die die strenge 2FA-Sperre (Schalter mfa_strict, 403 mfa_setup_required) versteht, ohne Daten zu
# verlieren (Bugs-DB 2786/2790). None = die Apps gibt es noch nicht; sobald ausgeliefert, hier eintragen (Warnung im Admin-Bereich).
MFA_STRICT_MIN_APP = None
# Funktionen dieses Servers fuer die Apps (/api/version "features"): Editoren/Anzeigen nur zeigen, wenn gemeldet.
# formula1 = Formel-Eigenschaften (Werte fertig in props, rtype im Schema, fx_err je Zeile, POST .../formula/check),
# rollup1 = Rollup-Eigenschaften (wie Formeln), dbgroup1 = Gruppieren nach Formel/Rollup (groups mit value),
# person1 = Personen-Eigenschaft (Werte als Handle/Prinzipal + people in /rows, GET .../people, Filter "me", db.assigned),
# file1 = Datei-Eigenschaft (Werte [{url, name, size, mime, image}], Hochladen ueber POST /api/files?note=<zeile>).
# move1 = POST /api/notes/{id}/blocks/move (Bloecke auf eine andere Seite), render1 = Vorschaubilder von Mathe/Mermaid
# (data.render mit stale) - beide 2.5 P6, docs/APP-API.md. mention1 = @Erwaehnungen (people-Woerterbuch in GET Seite und
# Kommentaren, Mitteilungen page.mention/comment.mention), synced1 = synchronisierte Bloecke (Kopien mit data.src, Durchschreiben
# mit X-Saga-Caps: sync1).
FEATURES = ("formula1", "rollup1", "dbgroup1", "person1", "file1", "move1", "render1",
            "relfilter1", "datetime1", "status1", "subtasks1", "tableopts1",      # 2.5 Paket 5 (docs/APP-API.md)
            "weather1", "habit1", "upcoming1", "chart1",                          # 2.5 Paket 4: Widgets Etappe 2, Diagramme
            "tasksrc1", "taskdue1", "capsrc1",                                    # 2.5 Paket 7: Aufgabenquellen, Zusammenfassung,
                                                                                  # POST /api/app/capture mit src
            "timeline1", "api1", "webhook1", "mcp1",                             # 2.5 Paket 1: Zeitleiste, /api/v1, Webhooks, MCP
            "import_notion1",                                                     # 2.5 Paket 2 E5: Notion-Import (docs/APP-API.md "Import")
            "import_trilium1",                                                    # 2.5: Trilium-Import (ZIP-Export, .db-Sicherung; docs/APP-API.md "Import")
            "mention1", "synced1",                                               # 2.5 P6-5/P6-6: Erwaehnungen, synchronisierte Bloecke
            "chatadm1",                                                          # 2.5 Gruppeninfo: PATCH /api/chats/{cid}/members/{who}
            "contacts1",                                                         # 2.5 Kontakte: GET/DELETE /api/chat/contacts (docs/APP-API-CHAT.md)
            "pagechatmembers1",                                                  # 2.5 Seiten-Chat: Mitglieder hinzufuegen/entfernen = Seite teilen
            "groupinfo2", "moddel1", "msgpin1", "block2", "report1",            # 2.5 Chat-Standard B (docs/APP-API-CHAT.md 8a-8f)
            "mute2", "chatpin1", "markunread1", "chathide1",                     # 2.5 Chat-Alltag A (PATCH /api/chats/{cid}, docs/APP-API-CHAT.md 9)
            "chatmention1", "chatfmt1", "chatmedia1",                            # 2.5 Chat-Alltag C: @Erwaehnung, Formatierung, ?has=file
            "bookorbit1",                                                        # 2.5: BookOrbit (/api/bookorbit/..., Widget-Art reading)
            "bookorbit2",                                                        # 2.5: BookOrbit-Markierungen als Seite (/api/bookorbit/notes)
            "bookorbit3",                                                        # 2.5: Buecher -> Buch -> Kapitelseiten, Liste ?filter=read
            "subpages1",                                                         # 2.5: Widget-Art subpages (Unterseiten als Liste/Galerie)
            "siegel1",                                                           # 2.5: Saga-Siegel als Seitensymbol (/siegel/..., /api/siegel)
            "pm1",                                                               # 2.5 Tiptap T2: Web-Editor kann Saga-Schema v2 (nur informativ)
            "userstatus1",                                                       # 2.6 (Bugs-DB 2029): eigener Status /api/account/status
            "contacts2",                                                         # 2.6 (Bugs-DB 2027a): Adressbuch /api/contacts (docs/APP-API.md)
            "pushrelay1",                                                        # 2.6 (Bugs-DB 2262): APNs-Abo mit keys/topic, E2E, Push-Relais (docs/PUSH-RELAY.md)
            "jobpush1",                                                          # 2.6 (Bugs-DB 2270): Push-Nutzlast 3, Knoepfe /api/ai/jobs/{id}/act
            "aitoday1",                                                          # 2.6 (Bugs-DB 2271 K-D): Tageszeile /api/ai/today, /api/app/today?line=1
            "memory1",                                                           # 2.6 (Bugs-DB 2581): Gedaechtnis /api/v1/memory, /api/account/memory (docs/MEMORY.md)
            "memory2",                                                           # 2.6 (Bugs-DB 2601/2603): Nickerchen nap/wake, Spalte Sensibel, Schattenmodus Phase 1 (docs/MEMORY.md 11-13)
            "aishare1",                                                          # 2.6 (Bugs-DB 2275 K-G): Teilen -> Auftrag (POST /api/ai/jobs source share + shared, APP-API-KI 14)
            "aistt1")                                                            # 2.6 (Bugs-DB 2274 K-F): Diktat POST /api/ai/transcribe, status.stt, jobs input dictation (APP-API-KI 15)
# mfagate1 (2.6, Bugs-DB 2777) = strenge 2FA-Sperre, 403 code mfa_setup_required, WS 4430 (docs/APP-API.md) - nur gemeldet,
#  solange der Server-Schalter mfa_strict an ist (app.py, saga/mfa_gate.features)
# (status1 in FEATURES ist seit 2.5 Paket 5 der Datenbank-Status; der eigene Status meldet sich hier als userstatus1 und
#  in GET /api/chat/me features als userstatus1)
# unfurl1 (2.5, Chat-Alltag C3) = GET /api/chat/unfurl - nur gemeldet, solange der Admin-Schalter chat_unfurl an ist (app.py).
# live1 (2.5, P3 Stufe 2) = WebSocket /api/collab (CRDT, docs/APP-API-COLLAB.md) - nur gemeldet, solange der Admin-Schalter
# notes.live an ist (app.py /api/version haengt es an); aus: Stufe 1 wie bisher.
LIVE_FEATURE = "live1"
REPO = os.environ.get("SAGA_UPDATE_REPO", "yggdrasil-sh/saga")


def parse(v):
    """'1.2.3' / 'v1.2.3' / '1.2.3-rc.7+abc' -> (1, 2, 3); Unlesbares -> (0, 0, 0)"""
    out = []
    for part in re.split(r"[-+]", str(v or "").strip().lstrip("vV"), maxsplit=1)[0].split(".")[:3]:
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple((out + [0, 0, 0])[:3])


def prerelease(v):
    """'2.2.0-rc.7+abc' -> 'rc.7', '2.2.0' -> '' (Build-Kennung zaehlt nicht)"""
    core = str(v or "").strip().split("+", 1)[0]
    return core.split("-", 1)[1] if "-" in core else ""


def channel(v=None):
    """'stable' fuer Releases, 'rc' fuer Release Candidates, sonst 'testing' (auch alte '-testing.<sha>'-Images)"""
    pre = prerelease(VERSION if v is None else v)
    if not pre:
        return "stable"
    return "rc" if pre == "rc" or pre.startswith("rc.") else "testing"


def _key(v):
    """Sortierschluessel nach SemVer: Vorabversion < Release; Vorab-Teile numerisch < Text, Zahlen als Zahlen."""
    pre = prerelease(v)
    if not pre:
        return parse(v) + (1, ())
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return parse(v) + (0, parts)


def newer(a, b):
    """ist a neuer als b? (2.2.0 > 2.2.0-rc.7 > 2.2.0-rc.6 > 2.1.0; Build-Kennung egal)"""
    return _key(a) > _key(b)
