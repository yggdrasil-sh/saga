"""Echo-Dots: Saga als Sprach-Client am ESPHome-Port des EchoMuse-Controllers (Bugs-DB 3256, E3; Konzept 13.2 und 13.4).

Je zugeordnetem Dot (echo_geraet) haelt Saga EINE Verbindung zu <Controller-Adresse>:<esphome_port> (Klartext-Protokoll,
saga/echo_proto.py, kein aioesphomeapi). Die Adresse ist die gepinnte IP des Controllers aus der Admin-Einstellung (keine
neue Namensaufloesung); Klartext nur zu nicht oeffentlichen Adressen und nur mit der Admin-Freigabe der Controller-Adresse
(eigene Liste echo_hosts, nicht allowed_hosts - Regel und Port-Entscheidung in saga/echo.py; fehlt sie: Status getrennt/nicht_frei, entzogen:
Trennung beim naechsten Abgleich). Der Controller nimmt genau einen Client je Dot an
(ein zweiter bekommt DisconnectResponse): Status "belegt", neuer Versuch nach PAUSE_MAX.
Ablauf der Verbindung: Hello -> DeviceInfo (Dot muss VOICE_ASSISTANT und API_AUDIO koennen) -> ListEntities (unbekannte Typen
ueberlesen, bis Done) -> SubscribeVoiceAssistant(subscribe, API_AUDIO). Pings in beide Richtungen; Stille > STILLE_S trennt.
Neuer Versuch mit Pause 1 -> 30 s (verdoppelt, zurueck auf 1 s nach einer Minute stabiler Verbindung).

Eine Runde (der Controller beginnt sie nach dem Wake Word):
  VoiceAssistantRequest(start) -> VoiceAssistantResponse(port 0), Ereignisse RUN_START, STT_START; der Ton (16 kHz S16 mono)
  kommt als VoiceAssistantAudio bis end (der Controller erkennt das Satzende selbst); hoechstens TON_MAX_S.
  Zugang wie bei einem Display (raum.aufloesen ohne Token): Besitzer da und nicht gesperrt, darf_koppeln, Dot nicht gesperrt,
  strenge 2FA-Sperre; dazu die Freigabe der Spracherkennung (raum_hoeren.sperre: Dienst eingerichtet, Ziel bestaetigt,
  Besitzer darf KI und hat "Diktat nur auf dem Geraet" aus). Geprueft bei jeder Runde und direkt vor dem Senden an den Dienst.
  Spracherkennung ueber ai_stt.aus_bytes (dieselben Kontingente wie /api/raum/v1/hoeren). Kein Text -> ERROR
  stt-no-text-recognized (der Controller beendet still). Sonst raum_ki.sprechen mit kann=[] (kein Bildschirm), dann
  STT_END{text}, INTENT_START, INTENT_END{conversation_id, continue_conversation}, TTS_START{text}, TTS_END{url}, RUN_END.
  Vor raum_ki.sprechen gilt die Bremse je Raumgeraet des Display-Endpunkts (raum_ki._bremse: RATE_N/Minute, RATE_H/Stunde);
  zu viele -> Fehlerton statt Antwort (die Verbindung bleibt).
  url = Einmal-Adresse von saga/echo_ton.py. Fehler (Sperre, Dienst, Zeit) -> kurzer Satz bzw. Fehlerton ueber dieselbe Adresse.
  VoiceAssistantRequest(start=False) bricht ab (Barge-in): laufende Arbeit wird verworfen, die Adresse ungueltig.
  Timer aus der Antwort (client_actions art timer) stellt saga/echo_timer.py beim Dot.
  Ducking wie beim Display (raum_medien.melden): an mit der Runde, aus nach AnnounceFinished bzw. Abbruch.
  Gespraech: der Controller vergibt je Runde eine neue conversation_id. Saga fuehrt das Gespraech nur weiter, wenn die
  letzte Antwort eine Rueckfrage war (weiter_zuhoeren -> continue_conversation, der Dot hoert ohne Weckwort weiter) und
  hoechstens raum_ki.GESPRAECH_S her ist - jedes neue Weckwort beginnt ein neues Gespraech (wie der Folgemodus am Display).
Nichts von Ton oder Text landet im Log; Zeilen nennen nur Geraet (Raumgeraet-ID), Zustand und Codes. Je Runde eine Messzeile
"echo-sprache: geraet=<id> zeiten audio_ende=<ms ab Rundenbeginn> stt=<ms> ki=<ms> ton_url=<ms ab Rundenbeginn>" (fehlende
Punkte entfallen); den Abruf des Tons misst saga/echo_ton.py ("echo-ton: ... abruf_ms erstes_byte_ms").
Antwort Satz fuer Satz (3260, Latenz): raum_ki.sprechen bekommt bei_satz. Beim ersten fertigen Satz der KI gehen STT_END,
INTENT_START, TTS_START{erster Satz} und TTS_END{url} sofort raus (url = echo_ton.adresse_strom); der Controller holt und
spielt ab, waehrend die KI noch schreibt (er spielt auf TTS_END, ohne auf INTENT_END zu warten - em_esphome). Der erste Satz
geht sofort an ElevenLabs, der Rest (aus "sagen") als zweiter Abschnitt, sobald die Antwort fertig ist; danach
INTENT_END{continue_conversation} und RUN_END, beides vor dem Ende des Tons. Ist "sagen" kein Fortsetzen des Gesagten
(Standardsatz nach refusal oder Fehler, Timer-Grenze), kommt es ganz als Abschluss. Kommt kein Satz (Schnellweg, Fehler
vor dem ersten Satz), bleibt alles wie vorher (eine Adresse fuer den ganzen Text)."""
import asyncio
import contextlib
import json
import secrets
import struct
import threading
import time

from db import connect as _db
from saga import echo, echo_geraete, echo_proto as P, i18n, raum
from saga.core import t

ZEIT_VERBINDEN = 5.0
ZEIT_HANDSHAKE = 10.0
PING_S = 20.0
STILLE_S = 60.0
PAUSE_MIN, PAUSE_MAX = 1.0, 30.0
STABIL_S = 60.0
TON_RATE = 16000
TON_MAX_S = 30.0
TON_MIN_S = 0.3
TON_MAX_BYTES = int(TON_MAX_S * TON_RATE * 2)
WARTE_TON_S = TON_MAX_S + 5.0
ENTITAETEN_MAX = 500
CLIENT_INFO = "Saga"

_lock = threading.Lock()
_status = {}                # controller_id -> {"zustand", "seit", "grund"}
_soll = {}                  # controller_id -> {"did", "uid", "port"}
_verb = {}                  # controller_id -> _Verbindung (nur in der Event-Schleife)
_tasks = {}                 # controller_id -> asyncio.Task
_gespraech = {}             # raum_device_id -> (gid, zeit)
_S = {"loop": None, "tick": None}


class _Belegt(Exception):
    pass


class _Weg(Exception):
    pass


# --- Zustand fuer die Oberflaeche --------------------------------------------------------------------------------------
def _setzen(cid, zustand, grund=""):
    with _lock:
        alt = _status.get(cid)
        if alt and alt["zustand"] == zustand and alt["grund"] == grund:
            return
        _status[cid] = {"zustand": zustand, "seit": time.time(), "grund": grund}
    print(f"echo-sprache: {_did_von(cid)} {zustand}{' ' + grund if grund else ''}", flush=True)


def _did_von(cid):
    s = _soll.get(cid)
    return f"geraet={s['did']}" if s else "geraet=?"


def status(cid):
    """-> {zustand: aus|verbindet|verbunden|belegt|getrennt|kann_nicht, seit, grund} fuer echo_geraete."""
    with _lock:
        s = _status.get(cid)
        return dict(s) if s else {"zustand": "aus", "seit": None, "grund": ""}


# --- Zugang je Runde (wie raum.aufloesen, aber ohne Token) -------------------------------------------------------------
def _konto_sprache(uid):
    """Sprache der Runde ohne Anfrage (wie core.account_lang): Konto > Server-Standard > zuletzt gesehene Sprache der
    Weboberflaeche > i18n.DEFAULT. Nie die Sprache des Kontexts: die Verbindung entsteht mal in einer Anfrage (deren
    Sprache), mal im Hintergrund - die Sprache der Runden hing sonst davon ab."""
    from saga.core import seen_lang, server_lang, user_lang
    try:
        return user_lang(uid) or server_lang() or seen_lang(uid) or i18n.DEFAULT
    except Exception:  # noqa: BLE001 - Datenbank gerade weg
        return i18n.DEFAULT


def zugang(did):
    """-> (dev|None, code|None, sprache des Kontos). Blockierend (Datenbank)."""
    from saga import mfa_gate
    from saga.core import user_info
    with _db() as c:
        r = c.execute(f"SELECT {raum._COLS} FROM raum_device WHERE id=? AND art='echo'", (did,)).fetchone()
    if not r:
        return None, raum.CODE_ENTKOPPELT, ""
    dev = raum._row(r)
    if user_info(dev["uid"]) is None:
        return dev, raum.CODE_KONTO_GESPERRT, ""
    lang = _konto_sprache(dev["uid"])
    if not raum.darf_koppeln(dev["uid"]):
        return dev, raum.CODE_NICHT_ERLAUBT, lang
    if dev["gesperrt"]:
        return dev, raum.CODE_GESPERRT, lang
    if mfa_gate.pending(dev["uid"]):
        return dev, "mfa", lang
    return dev, None, lang


def _sprache(dev, c):
    from saga import ai_stt
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    if e.get("sprache") in ai_stt.LANGS:
        return e["sprache"]
    if c.get("language") in ai_stt.LANGS:
        return c["language"]
    cur = i18n.get_lang()
    return cur if cur in ai_stt.LANGS else "de"


def _wav(pcm):
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE" + b"fmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, TON_RATE, TON_RATE * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm)) + pcm)


# --- Verbindung ----------------------------------------------------------------------------------------------------------
class _Verbindung:
    def __init__(self, cid, did, r, w):
        self.cid, self.did, self.r, self.w = cid, did, r, w
        self.leser = P.Leser()
        self.puffer = []
        self.zuletzt = time.monotonic()
        self.runde = None
        self.flags = 0

    def senden(self, nachricht, /, **f):              # positional-only: Felder heissen auch "name" (Timer)
        if not self.w.is_closing():
            self.w.write(P.encode(nachricht, **f))

    def ereignis(self, typ, **daten):
        self.senden("VoiceAssistantEventResponse", event_type=typ,
                    data=[{"name": k, "value": str(v)} for k, v in daten.items()])

    async def naechste(self, frist):
        """Naechste Nachricht (name, felder); Pings werden hier beantwortet."""
        ende = time.monotonic() + frist
        while True:
            while self.puffer:
                name, mid, f = self.puffer.pop(0)
                if name == "PingRequest":
                    self.senden("PingResponse")
                    continue
                if name == "DisconnectRequest":
                    self.senden("DisconnectResponse")
                    raise _Weg("getrennt")
                if name == "DisconnectResponse":
                    raise _Belegt()
                return name, f
            rest = ende - time.monotonic()
            if rest <= 0:
                raise asyncio.TimeoutError
            b = await asyncio.wait_for(self.r.read(16384), rest)
            if not b:
                raise _Weg("zu")
            self.zuletzt = time.monotonic()
            self.puffer.extend(self.leser.feed(b))

    async def warten_auf(self, erwartet, frist):
        ende = time.monotonic() + frist
        n = 0
        while True:
            name, f = await self.naechste(max(0.01, ende - time.monotonic()))
            if name == erwartet:
                return f
            n += 1
            if n > ENTITAETEN_MAX:
                raise _Weg("zu_viel")

    async def anmelden(self):
        self.senden("HelloRequest", client_info=CLIENT_INFO, api_version_major=P.API_MAJOR, api_version_minor=P.API_MINOR)
        await self.warten_auf("HelloResponse", ZEIT_HANDSHAKE)
        self.senden("DeviceInfoRequest")
        info = await self.warten_auf("DeviceInfoResponse", ZEIT_HANDSHAKE)
        self.flags = info.get("voice_assistant_feature_flags") or 0
        if not (self.flags & P.FEAT_VOICE_ASSISTANT and self.flags & P.FEAT_API_AUDIO):
            raise _Weg("kann_nicht")
        self.senden("ListEntitiesRequest")
        await self.warten_auf("ListEntitiesDoneResponse", ZEIT_HANDSHAKE)
        self.senden("SubscribeVoiceAssistantRequest", subscribe=True, flags=P.SUBSCRIBE_API_AUDIO)

    async def lauf(self):
        ping = time.monotonic() + PING_S
        while True:
            try:
                name, f = await self.naechste(max(0.05, ping - time.monotonic()))
            except asyncio.TimeoutError:
                if time.monotonic() - self.zuletzt > STILLE_S:
                    raise _Weg("stille") from None
                self.senden("PingRequest")
                ping = time.monotonic() + PING_S
                continue
            if name == "VoiceAssistantRequest":
                if f.get("start"):
                    self.abbrechen("neu")
                    self.senden("VoiceAssistantResponse", port=0)
                    self.runde = _Runde(self)
                else:
                    self.abbrechen("abbruch")
            elif name == "VoiceAssistantAudio":
                if self.runde is not None:
                    self.runde.ton(f.get("data") or b"", bool(f.get("end")))
            elif name == "VoiceAssistantAnnounceFinished":
                if self.runde is not None:
                    self.runde.fertig()
                    self.runde = None
            elif name == "GetTimeRequest":
                self.senden("GetTimeResponse", epoch_seconds=int(time.time()) & 0xFFFFFFFF)

    def abbrechen(self, grund):
        if self.runde is not None:
            self.runde.abbrechen(grund)
            self.runde = None

    def schliessen(self):
        self.abbrechen("zu")
        with contextlib.suppress(Exception):
            self.w.close()


class _Runde:
    def __init__(self, v):
        self.v = v
        self.id = secrets.token_hex(4)
        self.pcm = bytearray()
        self.ende = asyncio.Event()
        self.zu_lang = False
        self.dev = None
        self.geduckt = False
        self.t0 = time.monotonic()
        self.z = {}                                   # Messpunkte der Runde (ms), eine Logzeile "zeiten" am Ende
        self.strom = None                             # 3260: echo_ton.Strom, sobald der erste Satz der KI da ist
        self.gesagt = ""                              # 3260: schon an den Strom gegebener Anfang der Antwort
        self.stt, self.sprache = "", "de"
        v.ereignis(P.EV_RUN_START)
        v.ereignis(P.EV_STT_START)
        self.task = asyncio.ensure_future(self._arbeit())

    def ton(self, data, end):
        if self.ende.is_set():
            return
        if len(self.pcm) + len(data) > TON_MAX_BYTES:
            self.zu_lang = True
            data = data[:max(0, TON_MAX_BYTES - len(self.pcm))]
            end = True
        self.pcm += data
        if end:
            self.z["audio_ende"] = self._ms()
            self.ende.set()

    def _ms(self, ab=None):
        return int((time.monotonic() - (self.t0 if ab is None else ab)) * 1000)

    def _zeiten(self):
        """Eine Zeile je Runde fuer Feldtests: nur Millisekunden (audio_ende, ton_url ab Rundenbeginn; stt, ki als Dauer)."""
        teile = " ".join(f"{k}={self.z[k]}" for k in ("audio_ende", "stt", "ki", "ton_url") if k in self.z)
        print(f"echo-sprache: geraet={self.v.did} zeiten {teile}".rstrip(), flush=True)

    def _ducken(self, an):
        if self.dev is None or self.geduckt == an:
            return
        self.geduckt = an
        dev = self.dev
        try:
            from saga import raum_medien
            if an and not (raum_medien.ducking_an(dev.get("einstellungen")) or raum_medien.ducking_pause_an(dev.get("einstellungen"))):
                return
            raum_medien.melden(dev, an)
        except Exception as ex:  # noqa: BLE001 - Ducking darf die Runde nicht kippen
            print(f"echo-sprache: geraet={self.v.did} ducking {type(ex).__name__}", flush=True)

    def fertig(self):
        self._ducken(False)
        if not self.task.done():
            self.task.cancel()

    def abbrechen(self, grund):
        if not self.task.done():
            self.task.cancel()
        from saga import echo_ton
        echo_ton.verwerfen(self.v.did, self.id)
        self._ducken(False)
        self.pcm[:] = b""
        if grund == "abbruch":
            print(f"echo-sprache: geraet={self.v.did} runde abgebrochen", flush=True)

    def _sagen(self, text, sprache, gid="", weiter=False, art="stimme", stt=""):
        from saga import echo_ton
        url = echo_ton.adresse(self.dev or {"id": self.v.did, "uid": ""}, text, self.id, sprache, art=art)
        v = self.v
        v.ereignis(P.EV_STT_END, text=stt)
        v.ereignis(P.EV_INTENT_START)
        v.ereignis(P.EV_INTENT_END, conversation_id=gid or "", continue_conversation="1" if weiter else "0")
        v.ereignis(P.EV_TTS_START, text=text)
        v.ereignis(P.EV_TTS_END, url=url)
        v.ereignis(P.EV_RUN_END)
        self.z["ton_url"] = self._ms()
        self._zeiten()

    def _satz(self, text, fuell=False):
        """3260: fertiger Satz aus der laufenden KI-Antwort (raum_ki bei_satz). Beim ersten: Strom-Adresse und die Ereignisse
        bis TTS_END sofort. Der erste Satz der Antwort (und ein Fuellsatz) geht sofort in den Strom, weitere kommen am Ende
        mit dem Rest von "sagen"."""
        from saga import echo_ton
        if self.strom is None:
            url, self.strom = echo_ton.adresse_strom(self.dev, self.id)
            v = self.v
            v.ereignis(P.EV_STT_END, text=self.stt)
            v.ereignis(P.EV_INTENT_START)
            v.ereignis(P.EV_TTS_START, text=text)
            v.ereignis(P.EV_TTS_END, url=url)
            self.z["ton_url"] = self._ms()
        if fuell:
            self.strom.dazu(text)
        elif not self.gesagt:
            self.gesagt = text
            self.strom.dazu(text)

    def _strom_schluss(self, sagen, gid="", weiter=False):
        """3260: Antwort fertig - INTENT_END und RUN_END (vor dem Ende des Tons), dann der Rest in den Strom und Schluss."""
        v = self.v
        v.ereignis(P.EV_INTENT_END, conversation_id=gid or "", continue_conversation="1" if weiter else "0")
        v.ereignis(P.EV_RUN_END)
        self.strom.dazu(_rest(self.gesagt, sagen))
        self.strom.ende()
        self._zeiten()

    async def _arbeit(self):
        try:
            await self._ablauf()
        except asyncio.CancelledError:
            raise
        except Exception as ex:  # noqa: BLE001 - nie Inhalte ins Log
            print(f"echo-sprache: geraet={self.v.did} runde {type(ex).__name__}", flush=True)
            with contextlib.suppress(Exception):
                if self.strom is not None:            # 3260: es wird schon gesprochen - sauber abschliessen, kein Fehlerton
                    self._strom_schluss("")
                else:
                    self._sagen("", "de", art="fehler")
        finally:
            self.pcm[:] = b""

    async def _ablauf(self):
        from saga import ai_stt, raum_hoeren, raum_ki
        did = self.v.did
        dev, code, lang = await asyncio.to_thread(zugang, did)
        if lang:
            i18n.set_lang(lang)
        self.dev = dev
        if code is not None:
            print(f"echo-sprache: geraet={did} runde abgelehnt {code}", flush=True)
            try:
                await asyncio.wait_for(self.ende.wait(), WARTE_TON_S)
            except asyncio.TimeoutError:
                pass
            self._sagen("", "de", art="fehler")
            return
        self._ducken(True)
        c = await asyncio.to_thread(ai_stt.cfg)
        sprache = _sprache(dev, c)
        r = await asyncio.to_thread(raum_hoeren.sperre, dev, c)
        try:
            await asyncio.wait_for(self.ende.wait(), WARTE_TON_S)
        except asyncio.TimeoutError:
            pass
        if r is not None:                                        # Spracherkennung fuer diesen Echo nicht moeglich
            meldung = json.loads(bytes(r.body)).get("error") or ""
            print(f"echo-sprache: geraet={did} hoeren gesperrt {json.loads(bytes(r.body)).get('code')}", flush=True)
            self._sagen(meldung, sprache)
            return
        if len(self.pcm) < int(TON_MIN_S * TON_RATE * 2):
            self.v.ereignis(P.EV_ERROR, code="stt-no-text-recognized", message="")
            self._ducken(False)
            self._zeiten()
            return
        wav = _wav(bytes(self.pcm))
        self.pcm[:] = b""

        async def pruefe(frisch):
            d2, code2, _ = await asyncio.to_thread(zugang, did)
            if code2 is not None:
                return code2
            r2 = await asyncio.to_thread(raum_hoeren.sperre, d2, frisch)
            return None if r2 is None else (json.loads(bytes(r2.body)).get("code") or "gesperrt")
        t_stt = time.monotonic()
        hw = await asyncio.to_thread(raum_hoeren.whisper_hinweis, dev, sprache, c)      # 3109: Einkaufswoerter als Hinweis
        st, d = await ai_stt.aus_bytes(dev["uid"], wav, "wav", sprache, c, tag=f" echo={did}", pruefe=pruefe, dev=did, prompt=hw)
        self.z["stt"] = self._ms(t_stt)
        wav = None
        if st != 200:
            print(f"echo-sprache: geraet={did} stt {st} {d.get('code')}", flush=True)
            if st == 429:
                self._sagen(raum_ki._in_sprache(sprache, lambda: t("Zu viele Anfragen – bitte kurz warten.")), sprache)
            else:
                self._sagen("", sprache, art="fehler")
            return
        text = (d.get("text") or "").strip()
        if not text:
            self.v.ereignis(P.EV_ERROR, code="stt-no-text-recognized", message="")
            self._ducken(False)
            self._zeiten()
            return
        gid = None
        alt = _gespraech.get(did)
        if alt and time.monotonic() - alt[1] < raum_ki.GESPRAECH_S:
            gid = alt[0]
        wait = raum_ki._bremse(dev)                     # dieselbe Bremse je Raumgeraet wie POST /api/raum/v1/sprache
        if wait:
            print(f"echo-sprache: geraet={did} bremse {wait}s", flush=True)
            _gespraech.pop(did, None)
            self._sagen("", sprache, art="fehler", stt=text)
            return
        t_ki = time.monotonic()
        self.stt, self.sprache = text, sprache
        resp = await raum_ki.sprechen(dev, {"text": text, "sprache": sprache, "gespraech": gid, "kann": []}, bei_satz=self._satz)
        self.z["ki"] = self._ms(t_ki)
        try:
            b = json.loads(bytes(resp.body))
        except ValueError:
            b = {}
        sagen = b.get("sagen") if isinstance(b.get("sagen"), str) else ""
        gid = b.get("gespraech") if isinstance(b.get("gespraech"), str) else None
        if gid and b.get("weiter_zuhoeren"):
            _gespraech[did] = (gid, time.monotonic())
        else:
            _gespraech.pop(did, None)
        aktionen = b.get("client_actions") if isinstance(b.get("client_actions"), list) else []
        timer = [a for a in aktionen if isinstance(a, dict) and a.get("art") == "timer"]
        if timer:
            from saga import echo_timer
            for a in timer:
                ok = await asyncio.to_thread(echo_timer.starten, dev, a.get("name") or "", a.get("sekunden"))
                if not ok:                                      # z. B. Schnellweg bei schon drei laufenden Timern
                    print(f"echo-sprache: geraet={did} timer nicht gestellt", flush=True)
                    sagen = raum_ki._in_sprache(sprache, lambda: t("Höchstens drei Timer auf einmal."))
        print(f"echo-sprache: geraet={did} runde status={resp.status_code} ms={int((time.monotonic() - self.t0) * 1000)}", flush=True)
        if self.strom is not None:
            self._strom_schluss(sagen, gid or "", bool(b.get("weiter_zuhoeren")))
            return
        self._sagen(sagen, sprache, gid=gid or "", weiter=bool(b.get("weiter_zuhoeren")),
                    art="stimme" if sagen.strip() else "fehler", stt=text)


def _rest(gesagt, sagen):
    """3260: was nach dem schon gesprochenen Anfang noch zu sagen ist. Beginnt "sagen" (Leerraum vereinheitlicht) mit dem
    Gesagten -> der Rest; sonst (Standardsatz nach refusal oder Fehler, Timer-Grenze) "sagen" ganz als Abschluss."""
    g, s = " ".join((gesagt or "").split()), " ".join((sagen or "").split())
    if g and s.startswith(g):
        return s[len(g):].strip()
    return s


# --- Verbindungen verwalten ----------------------------------------------------------------------------------------------
def _ziel_ip(c):
    """Gepinnte IP des Controllers fuer die ESPHome-Ports -> (ip|None, grund). Nur nicht oeffentlich (Klartext) und nur mit
    der Freigabe der Controller-Adresse in echo_hosts (echo.admin_frei mit Host und Port der ADRESSE, nicht des Sprachports -
    Begruendung in saga/echo.py): grund "ziel" (keine passende Adresse) bzw. "nicht_frei" (Freigabe fehlt)."""
    from saga import raum_ha
    try:
        _, host, port = echo._teile(c)
    except echo.EchoFehler:
        return None, "ziel"
    ips = [str(a) for a in (raum_ha._ip(p) for p in c.get("pinned") or ()) if a is not None
           and raum_ha.klasse(str(a)) in ("privat", "intern")]
    if not ips:
        return None, "ziel"
    if not echo.admin_frei(host, port):
        return None, "nicht_frei"
    return ips[0], ""


async def _sitzung(cid):
    s = _soll.get(cid)
    if s is None:
        return
    ip, grund = _ziel_ip(echo.cfg())
    if ip is None:
        raise _Weg(grund)
    _setzen(cid, "verbindet")
    r, w = await asyncio.wait_for(asyncio.open_connection(ip, s["port"]), ZEIT_VERBINDEN)
    v = _Verbindung(cid, s["did"], r, w)
    _verb[cid] = v
    try:
        await v.anmelden()
        _setzen(cid, "verbunden")
        try:
            from saga import echo_timer
            for name, f in await asyncio.to_thread(echo_timer.nach_verbindung, s["did"]):
                v.senden(name, **f)
        except Exception as ex:  # noqa: BLE001
            print(f"echo-sprache: {_did_von(cid)} timer {type(ex).__name__}", flush=True)
        await v.lauf()
    finally:
        if _verb.get(cid) is v:
            _verb.pop(cid, None)
        v.schliessen()


async def _halten(cid):
    pause = PAUSE_MIN
    while cid in _soll:
        t0 = time.monotonic()
        try:
            await _sitzung(cid)
        except asyncio.CancelledError:
            raise
        except _Belegt:
            _setzen(cid, "belegt")
            pause = PAUSE_MAX
        except _Weg as ex:
            _setzen(cid, "kann_nicht" if str(ex) == "kann_nicht" else "getrennt", str(ex))
        except (OSError, asyncio.TimeoutError) as ex:
            _setzen(cid, "getrennt", "netz" if isinstance(ex, OSError) else "zeit")
        except P.ProtoFehler:
            _setzen(cid, "getrennt", "protokoll")
        if time.monotonic() - t0 > STABIL_S:
            pause = PAUSE_MIN
        await asyncio.sleep(pause)
        pause = min(PAUSE_MAX, pause * 2)


def _anpassen(soll):
    """In der Event-Schleife: Verbindungen an soll angleichen (neu, Port geaendert, weg)."""
    for cid in list(_tasks):
        neu = soll.get(cid)
        alt = _soll.get(cid)
        if neu is None or alt is None or neu != alt:
            _tasks.pop(cid).cancel()
            v = _verb.pop(cid, None)
            if v is not None:
                v.schliessen()
            if neu is None:
                with _lock:
                    _status.pop(cid, None)
    _soll.clear()
    _soll.update(soll)
    for cid in soll:
        if cid not in _tasks or _tasks[cid].done():
            _tasks[cid] = asyncio.ensure_future(_halten(cid))


def _planen(geraete):
    """Hook nach echo.abgleichen (Thread): welche Dots sollen eine Sprachverbindung haben?"""
    loop = _S["loop"]
    if loop is None:
        return
    if geraete is None and echo.frei():     # Controller gerade nicht erreichbar: bestehende Verbindungen nicht anfassen
        return
    soll = {}                               # (Freigabe entzogen: alle Sprachverbindungen trennen)
    if geraete is not None and echo.eingerichtet():
        for cid, z in echo_geraete.zuordnungen().items():
            g = geraete.get(cid)
            if g and g["approved"] and g["connected"] and g["esphome_port"]:
                soll[cid] = {"did": z["raum_device_id"], "uid": z["uid"], "port": g["esphome_port"]}
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(_anpassen, soll)


echo.bei_abgleich(_planen)


def senden_an(did, nachricht, /, **felder):
    """Aus jedem Thread: Nachricht an den Dot dieses Raumgeraets -> True, wenn eine Verbindung besteht (Zustellung nicht
    garantiert)."""
    loop = _S["loop"]
    cid = next((k for k, s in list(_soll.items()) if s["did"] == did), None)
    if loop is None or cid is None:
        return False
    with _lock:
        verbunden = (_status.get(cid) or {}).get("zustand") == "verbunden"
    if not verbunden:
        return False

    def tun():
        v = _verb.get(cid)
        if v is not None:
            v.senden(nachricht, **felder)
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(tun)
    return True


async def _tick():
    from saga import echo_timer
    while True:
        await asyncio.sleep(1.0)
        try:
            await asyncio.to_thread(echo_timer.faellig)
        except Exception as ex:  # noqa: BLE001
            print(f"echo-sprache: timer {type(ex).__name__}", flush=True)


def start():
    _S["loop"] = asyncio.get_running_loop()
    _S["tick"] = asyncio.ensure_future(_tick())


def stop():
    if _S["tick"] is not None:
        _S["tick"].cancel()
    for cid in list(_tasks):
        _tasks.pop(cid).cancel()
    for v in list(_verb.values()):
        v.schliessen()
    _verb.clear()
    _soll.clear()
    _S["loop"] = None
