"""Synchronisierte Bloecke (2.5, P6-6; Konzept P6 Abschnitt 6, Entscheidung P6-E5 A).

Modell
- Original: Block {type: "synced", id, data: {sid, blocks: [...]}} in Seite A - der Inhalt lebt dort (Versionen, Suche,
  Rueckverweise, Erwaehnungen zaehlen fuer A).
- Kopie: {type: "synced", id, data: {sid}} in Seite B - OHNE Inhalt im gespeicherten body. Beim Lesen setzt der Server
  data.blocks und data.src je Betrachter ein (expand): mit Zugriff auf A den aktuellen Inhalt, ohne Zugriff nur den
  Platzhalter src.noaccess (kein Titel, kein Inhalt, keine Seiten-ID).
- Tabellen (db.py): synced_block (sid -> Seite/Block des Originals, Eigentuemer, letzter Inhalt als Zwischenspeicher, rev
  der Seite dazu, gone_at = Original fehlt) und synced_ref (Seiten mit Kopien) - gepflegt in prepare/after_save in
  derselben Transaktion wie das Speichern; blocks/move fuehrt sie nach (moved).
- sid: 16 Zeichen [A-Za-z0-9]. Ein neues Original darf seine sid mitbringen (Web erzeugt sie), sonst vergibt der Server
  eine. Eine schon vergebene sid mit Original auf einer ANDEREN Seite macht den Block zur Kopie.

data.src beim Lesen (nie gespeichert; docs/APP-API.md "Synchronisierte Bloecke"):
  Original: {original: true, refs: N}                 Kopie mit Zugriff: {note: A, block, role, rev, refs: N}
  Original geloescht (Zugriff): {gone: true, ...}       Kein Zugriff: {noaccess: true}     Unbekannt: {missing: true}

Bearbeiten in der Kopie (Stufe 1 / JSON, Faehigkeit sync1): data.blocks wird per saga.merge in das Original
durchgeschrieben (Basis = Stand von A zu src.rev, aus note_base), sofern die speichernde Person 'Bearbeiten' auf A hat
und A nicht gesperrt ist; sonst ignoriert. Clients/Gegenstellen ohne sync1 (aeltere Apps) -> data.blocks ignoriert.
Danach: A rev+1, Version, Basis, Erwaehnungen, Live-Ereignisse an A und alle Seiten mit Kopien, Webhook page.updated fuer A.

Begrenzte Schreiber (4219, Schluessel mit roots / Auftraege): begrenzt(darf) gilt fuer alle Speichervorgaenge im Kontext.
Ein Original, dessen Seite darf(c, seite) nicht erlaubt, wird weder beschrieben ("denied") noch uebernommen noch neu als
Kopie auf eine Seite gesetzt. Gesetzt wird das an den Eingaengen der Schluessel (api_v1.schranke), nicht je Schreibweg.

Rechte beim Anlegen: eine NEUE Kopie (sid stand vorher nicht in der Seite) braucht mindestens 'Lesen' auf A - sonst faellt
der Block weg. Veroeffentlichen (publish_blocks): Inhalt nur, wenn A demselben Konto gehoert oder selbst veroeffentlicht ist.
Foederation: Kopien nur auf Seiten derselben Instanz (sids gelten je Server); fremde Betrachter bekommen den Inhalt nach
ihren Rechten auf A (note_get mit dem Prinzipal). Gegenstellen ohne sync1 sehen eine Rueckfall-Karte."""
import hashlib
import hmac
import json
import re
import secrets
import time
from contextlib import contextmanager
from contextvars import ContextVar

from saga import actor, bus
from saga.core import SECRET, t
from saga.notes import MAX_NEST_GELESEN, _iter_blocks, base_of, SENT_KOPIE, ensure_ids, keep_base, _snapshot, _check_file_refs, datei_pruefen
from saga.sharing import RANK, Access, mask_links, viewer

SID_RE = re.compile(r"[A-Za-z0-9]{16}")
_SID_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
CONTENT_MAX = 100_000                      # Zeichen JSON je synchronisiertem Inhalt (Zwischenspeicher)
REFS_FIRE_MAX = 200                        # Live-Ereignisse an hoechstens so viele Seiten mit Kopien
# 4311: synced_rev/src.rev ab SENT_MARKE ist keine Revision, sondern eine Zufallszahl, unter der die damals eingereichte
# Fassung liegt (s. write_through). Immer unter 2^31: die Android-App liest ein 32-Bit-Int
SENT_MARKE = 1 << 30


_DARF = ContextVar("saga_synced_darf", default=None)     # None = keine Schranke (Web, Live, Foederation)


@contextmanager
def begrenzt(darf):
    """Speichern im with-Block beruehrt nur Originale auf Seiten mit darf(c, seite) (4219)."""
    tok = _DARF.set(darf)
    try:
        yield
    finally:
        _DARF.reset(tok)


def setze_grenze(darf):
    """Wie begrenzt, fuer den Rest des laufenden Kontexts (Token-Anmeldung)."""
    _DARF.set(darf)


def _darf(c, nid):
    f = _DARF.get()
    return f is None or f(c, nid)


def new_sid():
    return "".join(secrets.choice(_SID_CHARS) for _ in range(16))


def _eigene_sid(nid, sid):
    """4341: sid, unter der die Seite nid ihren Inhalt von sid selbst weiterfuehrt - fest je (Seite, sid), nicht zu raten."""
    h = hmac.new(SECRET.encode(), f"saga-synced-eigen/v1:{nid}:{sid}".encode(), hashlib.sha256).digest()
    return "".join(_SID_CHARS[x % len(_SID_CHARS)] for x in h[:16])


def _lists(blocks, depth=0):
    """Alle Blocklisten (oberste Ebene, Spalten, Container) -> [liste]."""
    out = [blocks]
    if depth > 8:
        return out
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict) or not isinstance(b.get("data"), dict):
            continue
        d = b["data"]
        if b.get("type") == "columns" and isinstance(d.get("cols"), list):
            for col in d["cols"]:
                if isinstance(col, dict) and isinstance(col.get("blocks"), list):
                    out += _lists(col["blocks"], depth + 1)
        elif b.get("type") in ("toggle", "synced") and isinstance(d.get("blocks"), list):
            out += _lists(d["blocks"], depth + 1)
    return out


def _synced(doc):
    """Alle synced-Bloecke eines Dokuments (auch in Spalten/Ausklappbar) in Dokument-Reihenfolge."""
    try:
        return [b for b in _iter_blocks(doc.get("blocks") or [], grenze=MAX_NEST_GELESEN)      # 4288: auch tief sitzende Kopien
                if b.get("type") == "synced" and isinstance(b.get("data"), dict)]
    except (ValueError, RecursionError):
        return []


def sids_in(body):
    """sids aller synced-Bloecke eines gespeicherten Inhalts."""
    if not body or '"synced"' not in body:
        return []
    try:
        return [b["data"].get("sid") for b in _synced(json.loads(body)) if isinstance(b["data"].get("sid"), str)]
    except (ValueError, AttributeError):
        return []


def _flatten_nested(doc):
    """Synchronisierte Bloecke IN synchronisierten Bloecken gibt es nicht: innere Originale -> ihr Inhalt rueckt an ihre
    Stelle, innere Kopien fallen weg (nichts Eigenes geht verloren)."""
    for b in _synced(doc):
        inner = b["data"].get("blocks")
        if not isinstance(inner, list):
            continue
        out = []
        for x in inner:
            if isinstance(x, dict) and x.get("type") == "synced":
                xd = x.get("data") if isinstance(x.get("data"), dict) else {}
                out.extend(y for y in (xd.get("blocks") or []) if isinstance(y, dict) and y.get("type") != "synced")
            else:
                out.append(x)
        b["data"]["blocks"] = out


def _originale(blocks):
    """{sid: Block} der synced-Bloecke mit Inhalt, in beliebiger Tiefe."""
    return {x["data"]["sid"]: x for x in _synced({"blocks": blocks})
            if isinstance(x["data"].get("sid"), str) and isinstance(x["data"].get("blocks"), list)}


def _uebernehmbar(c, acc, uid, r_owner, r_nid, r_gone):
    """Darf uid ein Original, das an seiner bisherigen Stelle fehlt, an eine neue mitnehmen? (wie in prepare)"""
    return r_gone is not None and (uid == r_owner or RANK.get(acc.role(r_nid) or "", 0) >= RANK["edit"]) and _darf(c, r_nid)


def _innere(c, acc, a, uid, mine, theirs):
    """4330: synchronisierte Bloecke IM Inhalt einer Kopie (in Ausklappbloecken, Spalten) werden nie einzeln
    durchgeschrieben, sie gehen als Teil des Inhalts mit ins Original auf Seite a (aendert mine):
    - steht der innere Block dort mit Inhalt, bleibt er ein Original; ohne data.blocks geschickt behaelt er seinen Inhalt.
    - liegt sein Original auf einer anderen Seite, bleibt nur der Verweis {sid} (nichts wird dorthin geschrieben). Fehlt
      es dort (ausgeschnitten), geht der Inhalt nur mit, wenn die Person das Original mitnehmen darf - sonst koennte sich
      jemand mit erfundenem Inhalt ein fremdes Original aneignen.
    - ein neuer Verweis auf ein Original, das die Person nicht lesen darf, faellt weg."""
    stehen = _originale(theirs)
    bekannt = {x["data"].get("sid") for x in _synced({"blocks": theirs})}
    weg = set()
    for x in _synced({"blocks": mine}):                  # aussen vor innen
        d = x["data"]
        d.pop("src", None)
        d.pop("srev", None)
        sid = d.get("sid")
        if not isinstance(sid, str):
            continue
        has = isinstance(d.get("blocks"), list)
        if sid in stehen:
            if not has:
                d["blocks"] = json.loads(json.dumps(stehen[sid]["data"]["blocks"]))
            continue
        r = c.execute("SELECT owner, note_id, gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
        if not r or r[1] == a:
            continue
        if sid not in bekannt and (not acc.role(r[1]) and uid != r[0] or not _darf(c, r[1])):
            weg.add(id(x))
            continue
        if has and not _uebernehmbar(c, acc, uid, r[0], r[1], r[2]):
            d.pop("blocks")
    if weg:
        for lst in _lists(mine):
            lst[:] = [x for x in lst if id(x) not in weg]


def _canon(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


# --- Speichern ---------------------------------------------------------------------------------------------------------
def _abtrennen(c, nid, old_body, blocks):
    """4341: Inhalt, den die Seite nid gespeichert hat, dessen Original aber woanders eingetragen ist und dort fehlt
    (Duplikat, zurueckgeholte Fassung, eingespieltes Backup, Altbestand), bleibt hier als EIGENES Original mit neuer sid
    (aendert blocks). Niemand verliert etwas und niemand uebernimmt etwas - wer das Original auf seiner Seite wieder
    einfuegt, hat es zurueck. Schickt ein noch offener Reiter die alte sid, trifft er dasselbe eigene Original."""
    try:
        alt = _originale(json.loads(old_body)["blocks"]) if old_body else {}
    except (ValueError, KeyError, TypeError):
        return
    if not alt:
        return
    hier = {b["data"].get("sid") for b in blocks if isinstance(b["data"].get("sid"), str)}
    for b in blocks:
        d = b["data"]
        sid = d.get("sid")
        if not (isinstance(sid, str) and SID_RE.fullmatch(sid)):
            continue
        neu = _eigene_sid(nid, sid)
        if sid in alt:
            r = c.execute("SELECT note_id, gone_at FROM synced_block WHERE sid=? FOR UPDATE", (sid,)).fetchone()
            if not r or r[0] == nid or r[1] is None or not _darf(c, r[0]):
                continue
            r = c.execute("SELECT note_id FROM synced_block WHERE sid=?", (neu,)).fetchone()
            if r and r[0] != nid:                            # inzwischen weitergezogen
                neu = new_sid()
            quelle = sid
        elif neu in alt and neu not in hier:                 # alter Reiter
            quelle = neu
        else:
            continue
        d["sid"] = neu
        d.pop("srev", None)
        if not isinstance(d.get("blocks"), list):
            d["blocks"] = json.loads(json.dumps(alt[quelle]["data"]["blocks"]))


def prepare(c, owner, nid, uid, old_body, body, caps, acc=None):
    """Vor dem Schreiben von body in nid (pages._note_update, Format blocks): Kopien auf {sid} reduzieren, neue Originale
    registrieren, Durchschreiben vormerken. -> (neuer body, plan). plan wird nach dem UPDATE an after_save gegeben."""
    plan = {"through": [], "originals": {}, "copies": set(), "gone": [], "nid": nid, "owner": owner}
    if '"synced"' not in body and '"synced"' not in (old_body or ""):
        return body, plan
    acc = acc or Access(c, uid)
    doc = json.loads(body)
    _flatten_nested(doc)
    old_sids = set(sids_in(old_body))
    blocks = _synced(doc)
    _abtrennen(c, nid, old_body, blocks)
    rows = {}
    sids = sorted({b["data"].get("sid") for b in blocks if isinstance(b["data"].get("sid"), str) and SID_RE.fullmatch(b["data"]["sid"])})
    if sids:
        rows = {r[0]: r[1:] for r in c.execute(f"SELECT sid, owner, note_id, block_id, rev, gone_at FROM synced_block WHERE sid IN "
                                               f"({','.join('?' * len(sids))}) FOR UPDATE", tuple(sids)).fetchall()}
    drop, seen_orig, seen_any = set(), set(), set()
    drin = set()                                         # 4330: Bloecke im Inhalt einer Kopie gehoeren zu deren Inhalt
    # Bloecke mit Inhalt zuerst: steht eine Kopie derselben sid VOR dem Original, faellt die Kopie weg, nicht das Original
    for b in sorted(blocks, key=lambda x: not isinstance(x["data"].get("blocks"), list)):
        if id(b) in drin:
            continue
        d = b["data"]
        srev = d.pop("srev", None)
        sid = d.get("sid")
        if isinstance(sid, str) and sid in seen_any:
            drop.add(id(b))                              # dieselbe sid zweimal auf einer Seite: nur die erste bleibt
            drin.update(id(x) for x in _synced(d))
            continue
        if isinstance(sid, str):
            seen_any.add(sid)
        has = isinstance(d.get("blocks"), list)
        if not (isinstance(sid, str) and SID_RE.fullmatch(sid)):
            if has:                                      # neues Original ohne sid: Server vergibt sie
                sid = new_sid()
                while sid in rows:
                    sid = new_sid()
                d["sid"] = sid
            else:
                drop.add(id(b))                          # Kopie ohne gueltige sid: weg
                continue
        r = rows.get(sid)
        if r is None:
            if has and sid not in seen_orig:            # neues Original (sid vom Client)
                seen_orig.add(sid)
                plan["originals"][sid] = (b.get("id") or "", d["blocks"])
                rows[sid] = (owner, nid, b.get("id") or "", 0, None)
            else:
                d.pop("blocks", None)                    # unbekannte Kopie: bleibt als Verweis (Anzeige "nicht gefunden")
            continue
        r_owner, r_nid, r_bid, r_rev, r_gone = r
        if r_nid == nid and sid not in seen_orig and has:
            seen_orig.add(sid)                           # Original dieser Seite
            plan["originals"][sid] = (b.get("id") or "", d["blocks"])
            continue
        if r_gone is not None and has and sid not in seen_orig and "sync1" in caps and _uebernehmbar(
                c, acc, uid, r_owner, r_nid, r_gone):
            seen_orig.add(sid)                           # Original war weg (z. B. ausgeschnitten): diese Seite wird seine Heimat
            plan["originals"][sid] = (b.get("id") or "", d["blocks"])
            continue
        # Kopie
        drin.update(id(x) for x in _synced(d))
        if sid not in old_sids and r_nid != nid and (not acc.role(r_nid) and uid != r_owner or not _darf(c, r_nid)):
            drop.add(id(b))                              # neue Kopie ohne Lesezugriff auf das Original (bzw. 4219)
            continue
        if has and "sync1" in caps and r_nid != nid and (r_gone is None or not _darf(c, r_nid)):
            plan["through"].append((sid, json.loads(json.dumps(d["blocks"])), srev if isinstance(srev, int) and not isinstance(srev, bool) else None))
        d.pop("blocks", None)
        for k in [k for k in d if k != "sid"]:
            d.pop(k)
        if r_nid != nid:
            plan["copies"].add(sid)
    if drop:
        for lst in _lists(doc["blocks"]):
            lst[:] = [x for x in lst if id(x) not in drop]
    # Originale, die bisher in dieser Seite standen und jetzt fehlen
    if old_sids:
        mine = {r[0] for r in c.execute(f"SELECT sid FROM synced_block WHERE note_id=? AND gone_at IS NULL AND sid IN "
                                        f"({','.join('?' * len(old_sids))})", (nid, *sorted(old_sids))).fetchall()}
        plan["gone"] = sorted(mine - set(plan["originals"]))
    return json.dumps(doc, ensure_ascii=False), plan


def heimat_rev(c, rev, sids, nid):
    """4341: Revisionen sind je Seite gezaehlt, der Client merkt sich nur die Zahl (src.rev). Wechselt ein Original die
    Seite, muss die neue Heimat ueber jeder Zahl liegen, die an der alten ausgegeben wurde - sonst gaelte ein alter Stand
    als aktuell und ueberschriebe Fremdes. -> Revision, die die neue Seite mindestens braucht (rev oder mehr)."""
    for sid in sids:
        r = c.execute("SELECT s.note_id, s.rev, n.rev FROM synced_block s LEFT JOIN note n ON n.id=s.note_id WHERE s.sid=?", (sid,)).fetchone()
        if r and r[0] != nid:
            rev = max(rev, r[1] + 1, (r[2] or 0) + 1)
    return rev


def after_save(c, plan, uid, rev, now, origin=None):
    """Nach dem UPDATE der Seite: Tabellen nachfuehren, Durchschreiben ausfuehren, Seiten mit Kopien benachrichtigen.
    -> {sid: Ergebnis} fuer die Antwort (nur Durchschreiben: "ok" | "merged" | "denied" | "locked" | "gone" | "stale")."""
    nid, owner = plan["nid"], plan["owner"]
    changed = []
    neu = heimat_rev(c, rev, plan["originals"], nid)     # 4341: Original kommt von einer anderen Seite
    if neu != rev:
        c.execute("UPDATE note SET rev=? WHERE id=? AND uid=?", (neu, nid, owner))
        c.execute("UPDATE note_base SET rev=? WHERE note_id=? AND rev=?", (neu, nid, rev))
        rev = plan["rev"] = neu
    for sid, (bid, blocks) in plan["originals"].items():
        content = json.dumps(blocks, ensure_ascii=False)
        r = c.execute("SELECT content, note_id, gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
        if r is None:
            c.execute("INSERT INTO synced_block (sid, owner, note_id, block_id, content, rev, updated) VALUES (?,?,?,?,?,?,?)",
                      (sid, owner, nid, bid, content[:CONTENT_MAX], rev, now))
        else:
            c.execute("UPDATE synced_block SET owner=?, note_id=?, block_id=?, content=?, rev=?, updated=?, gone_at=NULL WHERE sid=?",
                      (owner, nid, bid, content[:CONTENT_MAX], rev, now, sid))
            if r[0] != content or r[1] != nid or r[2] is not None:
                changed.append(sid)
    for sid in plan["gone"]:
        c.execute("UPDATE synced_block SET gone_at=?, updated=? WHERE sid=? AND note_id=?", (now, now, sid, nid))
        changed.append(sid)
    have = {r[0] for r in c.execute("SELECT sid FROM synced_ref WHERE note_id=?", (nid,)).fetchall()}
    for sid in plan["copies"] - have:
        c.execute("INSERT INTO synced_ref (sid, note_id) VALUES (?,?) ON CONFLICT DO NOTHING", (sid, nid))
    for sid in have - plan["copies"]:
        c.execute("DELETE FROM synced_ref WHERE sid=? AND note_id=?", (sid, nid))
    res, revs = {}, {}
    for sid, blocks, srev in plan["through"]:
        res[sid] = write_through(c, uid, sid, blocks, srev, now, origin, skip=nid, revs=revs)
    plan["revs"] = revs                                  # nur bei ok/merged gesetzt: nie fuer Originale ohne Zugriff
    if changed:
        notify_refs(c, changed, uid, now, origin, skip=nid)
    return res


def _find(doc, sid):
    for b in _synced(doc):
        if b["data"].get("sid") == sid and isinstance(b["data"].get("blocks"), list):
            return b
    return None


def _tiefe_ok(doc):
    """Ganzes Dokument der Original-Seite noch speicherbar? (wie pages._tiefe_pruefen)"""
    from saga.pages import _json_depth_ok
    try:
        for _ in _iter_blocks(doc.get("blocks") or []):
            pass
    except ValueError:
        return False
    return _json_depth_ok(doc)


def _nach_id(blocks):
    return {b["id"]: b for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN) if isinstance(b.get("id"), str)}


def _umbenennen(blocks, karte):
    """Kopie der Blockliste mit den Block-IDs nach karte {alt: neu}."""
    out = json.loads(json.dumps(blocks))
    for b in list(_iter_blocks(out, grenze=MAX_NEST_GELESEN)):
        if isinstance(b.get("id"), str) and b["id"] in karte:
            b["id"] = karte[b["id"]]
    return out


def _traegt_kinder(b):
    d = b.get("data") or {}
    return isinstance(d.get("blocks"), list) or isinstance(d.get("cols"), list)


def _eigen(b):
    """Der Block ohne seine Kinder."""
    return dict(b, data={k: v for k, v in (b.get("data") or {}).items() if k not in ("blocks", "cols")})


def _nicht_mischbar(b, m, t):
    """Beide Seiten haben den eigenen Inhalt des Blocks geaendert und er laesst sich nicht Feld fuer Feld zusammenfuehren:
    die Art ist verschieden, oder er traegt Kinder und sein Inhalt kollidiert (ein Konfliktblock ohne Kinder reicht nicht).
    Aenderungen nur an Kindern zaehlen nicht: die fuehrt merge_doc Block fuer Block zusammen. b=None (keine Basis, z. B.
    geloescht und zurueckgeholt): verschiedene Fassungen nie mischen, beide behalten."""
    from saga import merge
    em, et = _eigen(m), _eigen(t)
    if _canon(em) == _canon(et):
        return False
    if b is None:
        return True
    eb = _eigen(b)
    if _canon(em) == _canon(eb) or _canon(et) == _canon(eb):
        return False
    if m.get("type") != t.get("type"):
        return True
    return (_traegt_kinder(m) or _traegt_kinder(t)) and merge._merge_block(eb, em, et, {"lost": []})[1] is not None


def _aus_basis(blocks, weg):
    """Bloecke mit den IDs in weg herausnehmen; ihre uebrigen Kinder ruecken an ihre Stelle."""
    out = []
    for b in blocks:
        d = b.get("data") if isinstance(b, dict) else None
        rest = []
        if isinstance(d, dict):
            for x in [d] + [col for col in d.get("cols") or [] if isinstance(col, dict)]:
                if isinstance(x.get("blocks"), list):
                    x["blocks"][:] = _aus_basis(x["blocks"], weg)
                    rest += x["blocks"]
        out += rest if isinstance(b, dict) and b.get("id") in weg else [b]
    return out


def _vermerk_angleichen(base, mine, theirs, ids):
    """Den Konflikt-Vermerk der eigenen Fassungen kennt der Client nicht: er zaehlt nicht als fremde Aenderung (sonst
    kaeme eine hier geloeschte Fassung wieder, und jede Umwandlung gaelte als Konflikt)."""
    ft = _nach_id(theirs)
    for blocks in (base, mine):
        for bid, b in _nach_id(blocks).items():
            h = (ft.get(bid, {}).get("tunes") or {}).get("hkconflict") if bid in ids else None
            if h:
                b["tunes"] = dict(b.get("tunes") or {}, hkconflict=h)


def _abspalten(base, mine, theirs, stempel):
    """4311: Nicht mischbare Bloecke - "theirs" bleibt unveraendert, die eigene Fassung kommt vollstaendig mit ihren Kindern
    und neuen IDs als Konfliktfassung daneben (aendert base und mine). -> {ID in mine: neue ID}."""
    neu = {}
    for bid in list(_nach_id(mine)):
        fb, fm, ft = _nach_id(base), _nach_id(mine), _nach_id(theirs)
        if not (bid in fm and bid in ft and _nicht_mischbar(fb.get(bid), fm[bid], ft[bid])):
            continue
        ziel = fm[bid]
        drin = set(_nach_id([ziel]))
        ids = {x: new_sid()[:12] for x in [bid] + list(drin)}
        # Aus der Basis gehen die Kinder, die in der eigenen Fassung bleiben oder ganz entfallen (dann gelten die von
        # theirs als neu und bleiben). Kinder, die in mine anderswo weiterleben, behalten ihre Basis. Der Block selbst
        # bleibt in der Basis: fuer merge_doc ist er hier geloescht und dort geaendert, theirs' Fassung bleibt also.
        woanders = set(fm) - drin - {bid}
        weg = (set(_nach_id([fb[bid]])) if bid in fb else set()) | drin
        base[:] = _aus_basis(base, weg - woanders - {bid})
        for x in list(_iter_blocks([ziel], grenze=MAX_NEST_GELESEN)):
            if x.get("id") in ids:
                x["id"] = ids[x["id"]]
        ziel["tunes"] = dict(ziel.get("tunes") or {}, hkconflict=dict(stempel, of=bid))
        neu.update(ids)
    return neu


def _eingereicht(c, a, sid, marke, by):
    """4311: (Inhalt, den dieser Client zur markierten Zahl eingereicht hat, Karte {seine Block-ID: ID im Original}) - oder
    (None, {}) (nicht mehr da, nie dagewesen, andere Person, andere Zahl): dann wird nichts geschrieben ("stale")."""
    r = c.execute("SELECT sent, format FROM note_base WHERE note_id=? AND sent LIKE ? ORDER BY rev DESC LIMIT 1",
                  (a, f'{SENT_KOPIE} [{int(marke)}, %')).fetchone()
    k = json.loads(r[0]).get("hk_kopie") if r and r[1] == "blocks" else None
    ob = _find(json.loads(ensure_ids(r[0], "blocks", a)), sid) if k and k[:3] == [marke, by, sid] else None
    return (ob["data"]["blocks"], k[3]) if ob else (None, {})


def write_through(c, uid, sid, blocks, srev, now, origin=None, skip=None, revs=None):
    """Bearbeiteten Inhalt einer Kopie in das Original schreiben (Stufe-1-Merge). revs[sid] = neuer Stand fuer den Client
    (src.rev). 4311: Der Client uebernimmt nur diese Zahl, nicht den Inhalt. Weicht das Ergebnis vom Eingereichten ab, legt
    note_base die eingereichte Fassung zu dieser Revision ab und die Zahl ist markiert: beim naechsten Speichern ist jene
    Fassung die Basis (wie base "sent" bei Seiten) - Fremdes bleibt, eigenes Weiterschreiben kollidiert nicht mit sich."""
    from saga import mentions, merge, nextcloud
    from saga.databases import sign_buttons
    from saga.sharing import names
    from saga.core import local_ref
    from saga.sharing import is_remote
    r = c.execute("SELECT note_id, rev, gone_at, content FROM synced_block WHERE sid=? FOR UPDATE", (sid,)).fetchone()
    if not r:
        return "gone"
    a = r[0]
    if not _darf(c, a):                  # 4219: vor allen anderen Pruefungen
        return "denied"
    if r[2] is not None:
        return "gone"
    acc = Access(c, uid)
    role = acc.role(a)
    if RANK.get(role or "", 0) < RANK["edit"]:
        return "denied"
    owner_a = acc.owner(a)
    row = c.execute("SELECT title, body, format, rev, locked, updated_by FROM note WHERE id=? AND uid=? AND deleted_at IS NULL FOR UPDATE",
                    (a, owner_a)).fetchone()
    if not row or row[2] != "blocks":
        return "gone"
    if row[4]:
        return "locked"
    if srev is None:
        return "stale"                                   # ohne Stand des Originals (src.rev beim Lesen) kein Durchschreiben
    doc = json.loads(ensure_ids(row[1], "blocks", a) or '{"blocks": []}')
    orig = _find(doc, sid)
    if orig is None:
        return "gone"
    theirs = orig["data"]["blocks"]
    mine = [x for x in blocks if isinstance(x, dict) and x.get("type") != "synced"]
    if uid != owner_a:                                   # verdeckte Verweistexte (Seiten ohne Zugriff) wieder einsetzen
        from saga.sharing import restore_links, title_of
        mine = json.loads(restore_links(json.dumps({"blocks": theirs}, ensure_ascii=False), json.dumps({"blocks": mine}, ensure_ascii=False),
                                        viewer(acc), title_of(c, owner_a)))["blocks"]
    _innere(c, acc, a, uid, mine, theirs)
    revs = {} if revs is None else revs
    if _canon(mine) == _canon(theirs):
        revs[sid] = row[3]
        return "ok"
    by = {"by": uid if is_remote(uid) else local_ref(uid), "name": names(c, [uid]).get(uid) or ""}
    base, karte = None, {}
    if srev >= SENT_MARKE:                               # 4311: zuerst - eine markierte Zahl ist nie "aktuell"
        base, karte = _eingereicht(c, a, sid, srev, by["by"])
    elif srev == row[3]:
        base = theirs                                    # seit dem Lesen unveraendert: einfach uebernehmen
    else:                                                # auch groesser: die Zahl stammt von einer frueheren Seite (4341)
        bs = base_of(c, a, srev)
        if bs and bs[2] == "blocks":
            ob = _find(json.loads(ensure_ids(bs[1], "blocks", a) or '{"blocks": []}'), sid)
            base = ob["data"]["blocks"] if ob else None
    if base is None:
        return "stale"                                   # Basis zu alt (nicht mehr in note_base): nichts ueberschreiben
    if _canon(mine) == _canon(base):                     # hier nichts geaendert: nichts schreiben, die Basis bleibt
        revs[sid] = srev
        return "ok"
    # 4311: Hat der Client Bloecke, die im Original inzwischen als eigene Fassung neben einer fremden stehen, gelten seine
    # IDs fuer diese Fassung. Nicht, wenn er sie selbst schon kennt (er hat den gelesenen Stand uebernommen)
    bekannt = set(_nach_id(mine)) | set(_nach_id(base))
    karte = {k: v for k, v in karte.items() if v not in bekannt}
    m, b0 = _umbenennen(mine, karte), _umbenennen(base, karte)
    _vermerk_angleichen(b0, m, theirs, set(karte.values()))
    stempel = dict({k: v for k, v in by.items() if v}, at=round(float(now), 3))
    abgespalten = _abspalten(b0, m, theirs, stempel)
    out, info = merge.merge_doc({"blocks": b0}, {"blocks": m}, {"blocks": theirs}, None, by, now)
    merged = out["blocks"]
    # Karte fuer das naechste Speichern: abgespaltene Bloecke und neue Konfliktbloecke ohne Kinder
    zurueck = {v: k for k, v in karte.items()}
    for alt, neu in abgespalten.items():
        karte[zurueck.get(alt, alt)] = neu
    fm, fo = _nach_id(m), _nach_id(merged)
    zurueck = {v: k for k, v in karte.items()}
    for x in info["conflicts"]:
        of = ((fo.get(x) or {}).get("tunes") or {}).get("hkconflict", {}).get("of")
        if of in fm and not _traegt_kinder(fm[of]):
            karte[zurueck.get(of, of)] = x
    info["conflicts"] += [v for k, v in abgespalten.items() if v in fo and (fo[v].get("tunes") or {}).get("hkconflict")]
    # IDs, die auf der Seite ausserhalb des Bereichs schon stehen (im Original herausgezogen, hier weiterbearbeitet),
    # bekommen neue - sonst benennt jedes Lesen den inneren Block um und das Original waechst mit jedem Speichern
    orig["data"]["blocks"] = []
    aussen = set(_nach_id(doc.get("blocks") or []))
    doppelt = {x: new_sid()[:12] for x in _nach_id(merged) if x in aussen}
    if doppelt:
        merged = _umbenennen(merged, doppelt)
        zurueck = {v: k for k, v in karte.items()}
        for alt, neu in doppelt.items():
            karte[zurueck.get(alt, alt)] = neu
        for x in _nach_id(merged).values():
            h = (x.get("tunes") or {}).get("hkconflict")
            if h and h.get("of") in doppelt:
                x["tunes"]["hkconflict"] = dict(h, of=doppelt[h["of"]])
    karte = {k: v for k, v in karte.items() if k in _nach_id(mine)}
    sent, marke = None, row[3] + 1
    if _canon(merged) != _canon(mine):                   # 4311: der Client zeigt weiter "mine"
        marke = SENT_MARKE + secrets.randbelow(SENT_MARKE)
        # nur der Block selbst: auf der ganzen Seite koennte eine ID doppelt stehen und wuerde beim Lesen umbenannt
        nur = dict(orig, data=dict(orig["data"], blocks=mine))
        sent = (row[0], json.dumps({"hk_kopie": [marke, by["by"], sid, karte], "blocks": [nur]}, ensure_ascii=False))
    orig["data"]["blocks"] = merged
    if not _tiefe_ok(doc):               # 4288: die Grenze gilt an der Stelle, an der das Original steht
        raise ValueError(t("Im Original wäre der synchronisierte Block damit zu tief verschachtelt."))
    try:
        datei_pruefen(c, owner_a, [json.dumps(merged, ensure_ascii=False)], [row[1]])     # 4220: Datei-Regel
        _check_file_refs(c, owner_a, merged)
    except ValueError as ex:
        raise ValueError(t("Bilder und Dateien im synchronisierten Block müssen dem Eigentümer des Originals gehören.")) from ex
    new_body = mentions.strip_foreign(c, owner_a, a, row[1], json.dumps(doc, ensure_ascii=False))
    if '"buttons"' in new_body or '"sig"' in new_body:
        new_body = sign_buttons(new_body, a, owner_a, uid, row[1])
    if '"nextcloud"' in new_body:
        try:
            new_body = nextcloud.check_body(uid, a, row[1], row[2], new_body)
        except nextcloud.Rejected:
            return "denied"
    vorher, eintragen = _originale(theirs), {}           # 4330/4341: innere Originale dieser Seite
    for s2, x in _originale(merged).items():
        if s2 == sid or not SID_RE.fullmatch(s2):
            continue
        r2 = c.execute("SELECT owner, note_id, gone_at FROM synced_block WHERE sid=? FOR UPDATE", (s2,)).fetchone()
        if r2 is None:                                   # neu: gleich eintragen, sonst zeigt eine Kopie "nicht gefunden"
            eintragen[s2] = x
        elif r2[1] == a:
            if s2 not in vorher or vorher[s2]["data"]["blocks"] != x["data"]["blocks"]:
                eintragen[s2] = x
        elif s2 not in vorher and _uebernehmbar(c, acc, uid, *r2):     # nur neu hereingekommen
            eintragen[s2] = x
    neu = heimat_rev(c, row[3] + 1, eintragen, a)        # 4341: zugezogenes Original hebt die Revision an
    _snapshot(c, owner_a, a, row[:3], now, force=bool(info.get("conflicts") or info.get("lost")), author=row[5], by=uid)
    c.execute("UPDATE note SET body=?, rev=?, updated_by=?, updated_actor=?, updated=? WHERE id=? AND uid=?",
              (new_body, neu, uid, actor.note_actor(), now, a, owner_a))
    keep_base(c, a, neu, row[0], new_body, "blocks", now, (row[3], row[0], row[1], row[2]), sent)
    revs[sid] = neu if sent is None else marke
    mentions.sync(c, owner_a, a, row[1], new_body, uid)
    c.execute("UPDATE synced_block SET content=?, rev=?, updated=? WHERE sid=?",
              (json.dumps(merged, ensure_ascii=False)[:CONTENT_MAX], neu, now, sid))
    for s2, x in eintragen.items():
        c.execute("INSERT INTO synced_block (sid, owner, note_id, block_id, content, rev, updated) VALUES (?,?,?,?,?,?,?) "
                  "ON CONFLICT (sid) DO UPDATE SET owner=excluded.owner, note_id=excluded.note_id, block_id=excluded.block_id, "
                  "content=excluded.content, rev=excluded.rev, updated=excluded.updated, gone_at=NULL",
                  (s2, owner_a, a, x.get("id") or "", json.dumps(x["data"]["blocks"], ensure_ascii=False)[:CONTENT_MAX], neu, now))
    innen = list(eintragen)
    bus.fire("note.saved", c, note_id=a, owner=owner_a, rev=neu, by=uid, updated=now, origin=origin)
    bus.fire("page.content", c, owner=owner_a, note_id=a, by=uid)        # Webhooks page.updated (A)
    notify_refs(c, [sid] + innen, uid, now, origin, skip=skip)
    return "merged" if info.get("conflicts") else "ok"


def notify_refs(c, sids, uid, now, origin=None, skip=None):
    """Live-Ereignis an alle Seiten mit Kopien dieser sids (ihre Revision bleibt - "updated" ist neuer)."""
    if not sids:
        return
    ph = ",".join("?" * len(sids))
    for nid, owner in c.execute(f"SELECT DISTINCT r.note_id, n.uid FROM synced_ref r JOIN note n ON n.id=r.note_id WHERE r.sid IN ({ph}) "
                                f"AND n.deleted_at IS NULL LIMIT {REFS_FIRE_MAX}", tuple(sids)).fetchall():
        if nid != skip:
            bus.fire("note.saved", c, note_id=nid, owner=owner, by=uid, updated=now, origin=origin, synced=True)


def moved(c, a, b, owner_b, moved_blocks, rev_b, now):
    """blocks/move: Originale wandern mit (synced_block.note_id = b), Kopien ebenso (synced_ref)."""
    sids_orig, sids_copy = {}, set()
    try:
        for x in _iter_blocks(moved_blocks):
            if x.get("type") != "synced" or not isinstance(x.get("data"), dict) or not isinstance(x["data"].get("sid"), str):
                continue
            if isinstance(x["data"].get("blocks"), list):
                sids_orig[x["data"]["sid"]] = x.get("id") or ""
            else:
                sids_copy.add(x["data"]["sid"])
    except (ValueError, RecursionError):
        return
    for sid, bid in sids_orig.items():
        c.execute("UPDATE synced_block SET note_id=?, owner=?, block_id=?, rev=?, updated=? WHERE sid=? AND note_id=?",
                  (b, owner_b, bid, rev_b, now, sid, a))
        c.execute("DELETE FROM synced_ref WHERE sid=? AND note_id=?", (sid, b))     # Kopie in b war bisher Verweis auf a
    for sid in sids_copy:
        r = c.execute("SELECT note_id FROM synced_block WHERE sid=?", (sid,)).fetchone()
        still = c.execute("SELECT body FROM note WHERE id=?", (a,)).fetchone()
        if not still or sid not in sids_in(still[0]):
            c.execute("DELETE FROM synced_ref WHERE sid=? AND note_id=?", (sid, a))
        if r and r[0] != b:
            c.execute("INSERT INTO synced_ref (sid, note_id) VALUES (?,?) ON CONFLICT DO NOTHING", (sid, b))
    if sids_orig:
        notify_refs(c, list(sids_orig), None, now)


# --- Lesen -------------------------------------------------------------------------------------------------------------
def _current(c, cache, a_nid):
    """(owner, rev, doc|None, deleted, locked) der Seite des Originals - einmal je Anfrage."""
    if a_nid not in cache:
        r = c.execute("SELECT uid, rev, body, format, deleted_at, locked FROM note WHERE id=?", (a_nid,)).fetchone()
        if not r:
            cache[a_nid] = (None, None, None, True, False)
        else:
            try:
                doc = json.loads(ensure_ids(r[2], r[3], a_nid)) if r[3] == "blocks" else None
            except ValueError:
                doc = None
            cache[a_nid] = (r[0], r[1], doc, r[4] is not None, bool(r[5]))
    return cache[a_nid]


def expand(c, body, nid, uid, acc=None, for_fed=False):
    """Gelesener Inhalt der Seite nid fuer uid: Kopien bekommen Inhalt und src (je nach Rechten auf das Original),
    Originale src (original, refs). -> body (unveraendert, wenn es keine synced-Bloecke gibt)."""
    if not body or '"synced"' not in body:
        return body
    try:
        doc = json.loads(body)
    except ValueError:
        return body
    blocks = _synced(doc)
    if not blocks:
        return body
    acc = acc or Access(c, uid)
    sids = sorted({b["data"].get("sid") for b in blocks if isinstance(b["data"].get("sid"), str) and SID_RE.fullmatch(b["data"]["sid"])})
    rows = {r[0]: r[1:] for r in c.execute(f"SELECT sid, owner, note_id, block_id, content, rev, gone_at FROM synced_block WHERE sid IN "
                                           f"({','.join('?' * len(sids))})", tuple(sids)).fetchall()} if sids else {}
    refs = dict(c.execute(f"SELECT r.sid, COUNT(*) FROM synced_ref r JOIN note n ON n.id=r.note_id WHERE n.deleted_at IS NULL AND r.sid IN "
                          f"({','.join('?' * len(sids))}) GROUP BY r.sid", tuple(sids)).fetchall()) if sids else {}
    cache, seen = {}, set()
    vis = viewer(acc)
    for b in blocks:
        d = b["data"]
        sid = d.get("sid")
        r = rows.get(sid) if isinstance(sid, str) else None
        has = isinstance(d.get("blocks"), list)
        if r is None:
            d["src"] = {"original": True, "refs": 0} if has else {"missing": True}
            if not has:
                d.pop("blocks", None)
            continue
        r_owner, a, r_bid, content, r_rev, gone = r
        if a == nid and has and sid not in seen:
            seen.add(sid)
            d["src"] = {"original": True, "refs": int(refs.get(sid, 0))}
            continue
        if sid in seen or a == nid:
            b["data"] = {"sid": sid, "src": {"missing": True}}
            continue
        seen.add(sid)
        # Kopie: Inhalt nur mit Zugriff auf das Original
        role = acc.role(a)
        own_a, rev_a, doc_a, deleted, locked = _current(c, cache, a)
        inner = None
        if not deleted and doc_a is not None:
            ob = _find(doc_a, sid)
            inner = ob["data"]["blocks"] if ob else None
        is_gone = gone is not None or inner is None
        allowed = bool(role) or uid == r_owner
        if not allowed:
            b["data"] = {"sid": sid, "src": {"noaccess": True}}
            continue
        if inner is None:
            try:
                inner = json.loads(content or "[]")
            except ValueError:
                inner = []
        part = json.dumps({"blocks": inner}, ensure_ascii=False)
        if uid != own_a and "/notes#" in part:           # Verweise im Inhalt: nur Titel, die der Betrachter sehen darf
            part = mask_links(part, "blocks", vis)
        src = {"note": a, "block": r_bid or "", "role": "owner" if uid == r_owner else (role or "view"),
               "rev": rev_a if not is_gone else r_rev, "refs": int(refs.get(sid, 0))}
        if is_gone:
            src["gone"] = True
            src["role"] = "view"
        elif locked and src["role"] != "owner":
            src["role"] = "view"
        b["data"] = {"sid": sid, "blocks": json.loads(part)["blocks"], "src": src}
    return json.dumps(doc, ensure_ascii=False)


def publish_blocks(c, uid, sid):
    """Veroeffentlichen einer Seite von uid: Inhalt einer Kopie -> Blockliste oder None (nicht zeigen). Nur, wenn das
    Original uid selbst gehoert oder seine Seite veroeffentlicht ist - und es nicht geloescht ist."""
    if not (isinstance(sid, str) and SID_RE.fullmatch(sid)):
        return None
    r = c.execute("SELECT owner, note_id, gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
    if not r or r[2] is not None:
        return None
    n = c.execute("SELECT body, format, deleted_at, uid FROM note WHERE id=?", (r[1],)).fetchone()
    if not n or n[2] is not None or n[1] != "blocks":
        return None
    if n[3] != uid and not c.execute("SELECT 1 FROM note_publish WHERE note_id=? AND active=1", (r[1],)).fetchone():
        from saga.publish import published_via
        if not published_via(c, n[3], r[1]):
            return None
    try:
        ob = _find(json.loads(n[0]), sid)
    except ValueError:
        return None
    return ob["data"]["blocks"] if ob else None


def drop_note(c, nid):
    """Seite endgueltig geloescht: Originale gelten als geloescht (letzter Inhalt bleibt fuer die Kopien)."""
    c.execute("UPDATE synced_block SET gone_at=? WHERE note_id=? AND gone_at IS NULL", (time.time(), nid))
