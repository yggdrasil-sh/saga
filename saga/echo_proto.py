"""Echo-Dots (Bugs-DB 3256, Konzept "Saga als EchoMuse-Controller" Abschnitt 13.2): die ESPHome-Native-API im Klartext,
nur der Teil, den ein Sprach-Client braucht - ohne neue Pakete (kein aioesphomeapi, kein protobuf).

Rahmen (Klartext, ESPHome "plaintext"): 0x00, varint Laenge der Nutzlast, varint Nachrichtentyp, Nutzlast (protobuf).
Laenge hoechstens 65535 (wie die Firmware und der EchoMuse-Controller), varints hoechstens 4 Byte.

Nachrichten: Nummern und Felder aus dem api.proto, das der EchoMuse-Controller 2.27.2 mitbringt
(controller/esphome/vendor/api_pb2.py, Stand aioesphomeapi 45.3.1) - Gegenprobe in tests/echo_proto.py mit Byte-Vektoren,
die mit dem echten protobuf aus diesem api_pb2 erzeugt wurden. Unbekannte Nachrichten und Felder werden ueberlesen (das
Protokoll ist abwaertskompatibel: neue Felder bekommen neue Nummern).

encode(nachricht, **felder) -> bytes (ganzer Rahmen); Lesen mit Leser.feed(bytes) -> [(name|None, typ, dict)]."""
import struct

PREAMBLE = 0x00
MAX_FRAME = 65535
_MAX_VARINT_BYTES = 4                 # Typ und Laenge: wie Firmware/Controller (verhindert Ueberlauf)

# --- Schema ------------------------------------------------------------------------------------------------------------
# Feldtyp: "string" | "bytes" | "bool" | "uint32" | "enum" | "fixed32" | "float" | ("msg", Name) ; ("rep", Typ) = wiederholt
_AUDIO_SETTINGS = {1: ("noise_suppression_level", "uint32"), 2: ("auto_gain", "uint32"), 3: ("volume_multiplier", "float")}
_EVENT_DATA = {1: ("name", "string"), 2: ("value", "string")}
_WAKE_WORD = {1: ("id", "string"), 2: ("wake_word", "string"), 3: ("trained_languages", ("rep", "string"))}
SUB = {"VoiceAssistantAudioSettings": _AUDIO_SETTINGS, "VoiceAssistantEventData": _EVENT_DATA,
       "VoiceAssistantWakeWord": _WAKE_WORD}

MESSAGES = {
    1: ("HelloRequest", {1: ("client_info", "string"), 2: ("api_version_major", "uint32"), 3: ("api_version_minor", "uint32")}),
    2: ("HelloResponse", {1: ("api_version_major", "uint32"), 2: ("api_version_minor", "uint32"), 3: ("server_info", "string"),
                          4: ("name", "string")}),
    3: ("AuthenticationRequest", {1: ("password", "string")}),
    4: ("AuthenticationResponse", {1: ("invalid_password", "bool")}),
    5: ("DisconnectRequest", {}),
    6: ("DisconnectResponse", {}),
    7: ("PingRequest", {}),
    8: ("PingResponse", {}),
    9: ("DeviceInfoRequest", {}),
    10: ("DeviceInfoResponse", {1: ("uses_password", "bool"), 2: ("name", "string"), 3: ("mac_address", "string"),
                                4: ("esphome_version", "string"), 6: ("model", "string"), 8: ("project_name", "string"),
                                9: ("project_version", "string"), 12: ("manufacturer", "string"), 13: ("friendly_name", "string"),
                                17: ("voice_assistant_feature_flags", "uint32"), 16: ("suggested_area", "string")}),
    11: ("ListEntitiesRequest", {}),
    19: ("ListEntitiesDoneResponse", {}),
    20: ("SubscribeStatesRequest", {}),
    36: ("GetTimeRequest", {}),
    37: ("GetTimeResponse", {1: ("epoch_seconds", "fixed32"), 2: ("timezone", "string")}),
    89: ("SubscribeVoiceAssistantRequest", {1: ("subscribe", "bool"), 2: ("flags", "uint32")}),
    90: ("VoiceAssistantRequest", {1: ("start", "bool"), 2: ("conversation_id", "string"), 3: ("flags", "uint32"),
                                   4: ("audio_settings", ("msg", "VoiceAssistantAudioSettings")),
                                   5: ("wake_word_phrase", "string")}),
    91: ("VoiceAssistantResponse", {1: ("port", "uint32"), 2: ("error", "bool")}),
    92: ("VoiceAssistantEventResponse", {1: ("event_type", "enum"), 2: ("data", ("rep", ("msg", "VoiceAssistantEventData")))}),
    106: ("VoiceAssistantAudio", {1: ("data", "bytes"), 2: ("end", "bool")}),
    115: ("VoiceAssistantTimerEventResponse", {1: ("event_type", "enum"), 2: ("timer_id", "string"), 3: ("name", "string"),
                                               4: ("total_seconds", "uint32"), 5: ("seconds_left", "uint32"),
                                               6: ("is_active", "bool")}),
    119: ("VoiceAssistantAnnounceRequest", {1: ("media_id", "string"), 2: ("text", "string"),
                                            3: ("preannounce_media_id", "string"), 4: ("start_conversation", "bool")}),
    120: ("VoiceAssistantAnnounceFinished", {1: ("success", "bool")}),
    121: ("VoiceAssistantConfigurationRequest", {}),
    122: ("VoiceAssistantConfigurationResponse", {1: ("available_wake_words", ("rep", ("msg", "VoiceAssistantWakeWord"))),
                                                  2: ("active_wake_words", ("rep", "string")),
                                                  3: ("max_active_wake_words", "uint32")}),
}
IDS = {name: mid for mid, (name, _) in MESSAGES.items()}

# Enums (api.proto)
EV_ERROR, EV_RUN_START, EV_RUN_END, EV_STT_START, EV_STT_END = 0, 1, 2, 3, 4
EV_INTENT_START, EV_INTENT_END, EV_TTS_START, EV_TTS_END = 5, 6, 7, 8
EV_STT_VAD_START, EV_STT_VAD_END = 11, 12
TIMER_STARTED, TIMER_UPDATED, TIMER_CANCELLED, TIMER_FINISHED = 0, 1, 2, 3
SUBSCRIBE_API_AUDIO = 1                 # VoiceAssistantSubscribeFlag: Ton ueber die API-Verbindung (nicht UDP)
# VoiceAssistantFeature (DeviceInfoResponse.voice_assistant_feature_flags)
FEAT_VOICE_ASSISTANT, FEAT_SPEAKER, FEAT_API_AUDIO, FEAT_TIMERS, FEAT_ANNOUNCE = 1, 2, 4, 8, 16
FEAT_START_CONVERSATION = 32
API_MAJOR, API_MINOR = 1, 10            # wie HA/aioesphomeapi und der EchoMuse-Controller


class ProtoFehler(Exception):
    """Kaputter Rahmen oder kaputte Nutzlast - die Verbindung wird geschlossen."""


# --- varint / Felder ---------------------------------------------------------------------------------------------------
def _varint(n):
    if n < 0:
        n &= (1 << 64) - 1                       # negative int32/enum wie protobuf: 10 Byte Zweierkomplement
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(b, i, limit=10):
    r = s = 0
    for k in range(limit):
        if i >= len(b):
            raise ProtoFehler("varint")
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        s += 7
        if not x & 0x80:
            return r, i
    raise ProtoFehler("varint zu lang")


def _typ(t):
    return SUB[t[1]] if isinstance(t, tuple) and t[0] == "msg" else None


def _enc_feld(num, t, v):
    if isinstance(t, tuple) and t[0] == "rep":
        return b"".join(_enc_feld(num, t[1], x) for x in (v or ()))
    if isinstance(t, tuple) and t[0] == "msg":
        body = _enc_body(SUB[t[1]], v or {})
        return _varint(num << 3 | 2) + _varint(len(body)) + body
    if t in ("string", "bytes"):
        raw = v.encode("utf-8") if isinstance(v, str) else bytes(v or b"")
        if not raw:
            return b""
        return _varint(num << 3 | 2) + _varint(len(raw)) + raw
    if t == "bool":
        return _varint(num << 3) + b"\x01" if v else b""
    if t in ("uint32", "enum"):
        return _varint(num << 3) + _varint(int(v)) if v else b""
    if t == "fixed32":
        return _varint(num << 3 | 5) + struct.pack("<I", int(v)) if v else b""
    if t == "float":
        return _varint(num << 3 | 5) + struct.pack("<f", float(v)) if v else b""
    raise ValueError(t)


def _enc_body(schema, felder):
    namen = {n for n, _ in schema.values()}
    for k in felder:
        if k not in namen:
            raise KeyError(k)
    out = bytearray()
    for num in sorted(schema):                   # Feldnummern aufsteigend, wie protobuf serialisiert
        n, t = schema[num]
        if n in felder:
            out += _enc_feld(num, t, felder[n])
    return bytes(out)


def _leer(t):
    if isinstance(t, tuple):
        return [] if t[0] == "rep" else {}
    return {"string": "", "bytes": b"", "bool": False}.get(t, 0)


def _dec_body(schema, b):
    out = {n: _leer(t) for _, (n, t) in schema.items()}
    i = 0
    while i < len(b):
        key, i = _read_varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _read_varint(b, i)
        elif wt == 2:
            n, i = _read_varint(b, i)
            if i + n > len(b):
                raise ProtoFehler("laenge")
            v, i = b[i:i + n], i + n
        elif wt == 5:
            if i + 4 > len(b):
                raise ProtoFehler("fixed32")
            v, i = b[i:i + 4], i + 4
        elif wt == 1:
            if i + 8 > len(b):
                raise ProtoFehler("fixed64")
            v, i = b[i:i + 8], i + 8
        else:
            raise ProtoFehler("wire type")
        if num not in schema:
            continue                                         # unbekanntes Feld: ueberlesen
        name, t = schema[num]
        rep = isinstance(t, tuple) and t[0] == "rep"
        et = t[1] if rep else t
        val = _dec_wert(et, wt, v)
        if rep:
            out[name].append(val)
        else:
            out[name] = val
    return out


def _dec_wert(t, wt, v):
    if isinstance(t, tuple) and t[0] == "msg":
        if wt != 2:
            raise ProtoFehler("msg")
        return _dec_body(SUB[t[1]], bytes(v))
    if t == "string":
        if wt != 2:
            raise ProtoFehler("string")
        return bytes(v).decode("utf-8", "replace")
    if t == "bytes":
        if wt != 2:
            raise ProtoFehler("bytes")
        return bytes(v)
    if t == "bool":
        return bool(v) if wt == 0 else False
    if t in ("uint32", "enum"):
        if wt != 0:
            raise ProtoFehler("varint erwartet")
        return v & 0xFFFFFFFF if t == "uint32" else (v - (1 << 64) if v >= 1 << 63 else v)
    if t == "fixed32":
        return struct.unpack("<I", bytes(v))[0] if wt == 5 else 0
    if t == "float":
        return struct.unpack("<f", bytes(v))[0] if wt == 5 else 0.0
    raise ValueError(t)


# --- Rahmen ------------------------------------------------------------------------------------------------------------
def nutzlast(nachricht, /, **felder):
    return _enc_body(MESSAGES[IDS[nachricht]][1], felder)


def encode(nachricht, /, **felder):
    """Ganzer Rahmen fuer die Nachricht (Klartext). Positionsparameter: Felder duerfen "name" heissen."""
    body = nutzlast(nachricht, **felder)
    if len(body) > MAX_FRAME:
        raise ValueError("Nachricht zu gross")
    return bytes([PREAMBLE]) + _varint(len(body)) + _varint(IDS[nachricht]) + body


def decode(mid, body):
    """(typ, nutzlast) -> (name|None, dict). Unbekannter Typ: (None, {})."""
    m = MESSAGES.get(mid)
    if m is None:
        return None, {}
    return m[0], _dec_body(m[1], body)


class Leser:
    """Stroemender Rahmen-Leser: feed(bytes) -> Liste fertiger (name|None, typ, felder). ProtoFehler bei kaputtem Strom
    (falsches Praeambel-Byte, Laenge ueber MAX_FRAME, zu lange varints) - dann die Verbindung schliessen."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            b = self.buf
            if not b:
                return out
            if b[0] != PREAMBLE:
                raise ProtoFehler("praeambel")      # 0x01 = Noise (verschluesselt) - nicht unterstuetzt
            try:
                n, i = _read_varint(b, 1, _MAX_VARINT_BYTES)
                mid, i = _read_varint(b, i, _MAX_VARINT_BYTES)
            except ProtoFehler:
                if len(b) < 1 + 2 * _MAX_VARINT_BYTES:
                    return out                        # Kopf noch unvollstaendig
                raise
            if n > MAX_FRAME:
                raise ProtoFehler("rahmen zu gross")
            if len(b) < i + n:
                return out
            body = bytes(b[i:i + n])
            del b[:i + n]
            name, felder = decode(mid, body)
            out.append((name, mid, felder))
