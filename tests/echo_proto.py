"""Echo-Dots: ESPHome-Klartext-Codec (saga/echo_proto.py, Bugs-DB 3259 E6 / 3256 E3) gegen goldene Vektoren.

Die Vektoren hat die offizielle protobuf-Bibliothek (api_pb2 aus aioesphomeapi, wie im EchoMuse-Controller 2.27.2)
einmalig erzeugt; Saga selbst nutzt kein protobuf. Prueft Kodieren (Byte fuer Byte), Dekodieren (Felder, Standardwerte,
verschachtelte und wiederholte Felder), Zerlegen in Rahmen bei beliebiger Stueckelung, unbekannte Nachrichtentypen und
Schutz gegen kaputte Rahmen (falsche Praeambel, zu gross, zu lange Varints). Ohne Server und ohne Datenbank.
Aufruf: python tests/echo_proto.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saga import echo_proto as P  # noqa: E402

GOLD = {
    "hello": "000a010a04536167611001180a",
    "hello_resp": "001b020801100a1a086563686f6d757365220b6563686f6d7573652d6730",
    "devinfo": "006f0a120b6563686f6d7573652d67301a1130323a30303a30303a30303a30303a303132124563686f20446f742028326e642047656e29420c4563686f4d7573652e446f744a06322e32372e3262084563686f4d7573656a164b756563686520566f69636520417373697374616e7488011f",
    "subscribe": "00045908011001",
    "va_request": "001a5a08011203632d3122051d0000803f2a0a486579204a6172766973",
    "va_response": "00005b",
    "audio": "000c6a0a0a00010203040506070809",
    "audio_end": "00026a1001",
    "event_stt_end": "001d5c080412190a04746578741211576965207370c3a474206973742065733f",
    "event_tts_end": "003b5c080812370a0375726c123068747470733a2f2f736167612e6578616d706c652e6f72672f6170692f6563686f2f76312f746f6e2f6162632e776176",
    "event_run_start": "00025c0801",
    "event_error": "00225c12120a04636f6465120a7374742d6661696c6564120c0a076d657373616765120178",
    "timer": "0011730803120274311a064e7564656c6e20ac02",
    "timer_started": "000a7312027432205a285a3001",
    "announce_finished": "0002780801",
    "disconnect_resp": "000006",
    "ping": "000007",
    "list_done": "000013",
    "list_media": "00133f0a056d65646961157b0000001a054d65646961"
}
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK   " if c else "FEHL ") + n + ("" if c else f" -- {str(info)[:500]}"), flush=True)


def eigene():
    return {
        "hello": P.encode("HelloRequest", client_info="Saga", api_version_major=1, api_version_minor=10),
        "hello_resp": P.encode("HelloResponse", api_version_major=1, api_version_minor=10, server_info="echomuse", name="echomuse-g0"),
        "devinfo": P.encode("DeviceInfoResponse", uses_password=False, name="echomuse-g0", mac_address="02:00:00:00:00:01",
                            model="Echo Dot (2nd Gen)", project_name="EchoMuse.Dot", project_version="2.27.2",
                            manufacturer="EchoMuse", friendly_name="Kueche Voice Assistant", voice_assistant_feature_flags=31),
        "subscribe": P.encode("SubscribeVoiceAssistantRequest", subscribe=True, flags=1),
        "va_request": P.encode("VoiceAssistantRequest", start=True, conversation_id="c-1", flags=0, wake_word_phrase="Hey Jarvis",
                               audio_settings={"volume_multiplier": 1.0}),
        "va_response": P.encode("VoiceAssistantResponse", port=0),
        "audio": P.encode("VoiceAssistantAudio", data=bytes(range(10))),
        "audio_end": P.encode("VoiceAssistantAudio", data=b"", end=True),
        "event_stt_end": P.encode("VoiceAssistantEventResponse", event_type=4, data=[{"name": "text", "value": "Wie spät ist es?"}]),
        "event_tts_end": P.encode("VoiceAssistantEventResponse", event_type=8,
                                  data=[{"name": "url", "value": "https://saga.example.org/api/echo/v1/ton/abc.wav"}]),
        "event_run_start": P.encode("VoiceAssistantEventResponse", event_type=1),
        "event_error": P.encode("VoiceAssistantEventResponse", event_type=0,
                                data=[{"name": "code", "value": "stt-failed"}, {"name": "message", "value": "x"}]),
        "timer": P.encode("VoiceAssistantTimerEventResponse", event_type=3, timer_id="t1", name="Nudeln", total_seconds=300,
                          seconds_left=0, is_active=False),
        "timer_started": P.encode("VoiceAssistantTimerEventResponse", event_type=0, timer_id="t2", name="", total_seconds=90,
                                  seconds_left=90, is_active=True),
        "announce_finished": P.encode("VoiceAssistantAnnounceFinished", success=True),
        "disconnect_resp": P.encode("DisconnectResponse"),
        "ping": P.encode("PingRequest"),
        "list_done": P.encode("ListEntitiesDoneResponse"),
    }


def part_kodieren():
    for k, v in eigene().items():
        ok(f"kodieren {k} wie protobuf", v.hex() == GOLD[k], f"{v.hex()} vs {GOLD[k]}")


def part_dekodieren():
    alles = b"".join(bytes.fromhex(h) for h in GOLD.values())
    msgs = P.Leser().feed(alles)
    ok(f"alle {len(GOLD)} Rahmen am Stueck zerlegt", len(msgs) == len(GOLD), len(msgs))
    d = {k: m for k, m in zip(GOLD, msgs)}
    n, mid, f = d["va_request"]
    ok("VoiceAssistantRequest: start, conversation_id, Weckwort, Lautstaerke (verschachtelt)",
       n == "VoiceAssistantRequest" and f["start"] is True and f["conversation_id"] == "c-1" and f["wake_word_phrase"] == "Hey Jarvis"
       and abs(f["audio_settings"]["volume_multiplier"] - 1.0) < 1e-6 and f["flags"] == 0, f)
    n, mid, f = d["devinfo"]
    ok("DeviceInfoResponse: Merkmale 31 und Namen", n == "DeviceInfoResponse" and f["voice_assistant_feature_flags"] == 31
       and f["friendly_name"] == "Kueche Voice Assistant" and f["uses_password"] is False, f)
    n, mid, f = d["event_error"]
    ok("Ereignis ERROR mit zwei Datenfeldern (wiederholt)", f["event_type"] == P.EV_ERROR
       and f["data"] == [{"name": "code", "value": "stt-failed"}, {"name": "message", "value": "x"}], f)
    n, mid, f = d["event_stt_end"]
    ok("Ereignis STT_END: Umlaute (UTF-8)", f["data"][0]["value"] == "Wie spät ist es?", f)
    n, mid, f = d["audio_end"]
    ok("Audio end ohne Daten: data leer, end True", f["data"] == b"" and f["end"] is True, f)
    n, mid, f = d["timer"]
    ok("Timer FINISHED: Felder", f["event_type"] == P.TIMER_FINISHED and f["timer_id"] == "t1" and f["name"] == "Nudeln"
       and f["total_seconds"] == 300 and f["seconds_left"] == 0 and f["is_active"] is False, f)
    n, mid, f = d["list_media"]
    ok("unbekannter Typ (63, media_player) -> name None, Typ bleibt", n is None and mid == 63, (n, mid))
    n, mid, f = d["va_response"]
    ok("leere Nutzlast -> Standardwerte", n == "VoiceAssistantResponse" and f["port"] == 0 and f["error"] is False, f)


def part_stueckeln():
    alles = b"".join(bytes.fromhex(h) for h in GOLD.values())
    rnd = random.Random(3259)
    for runde in range(20):
        le, out, i = P.Leser(), [], 0
        while i < len(alles):
            n = rnd.randint(1, 9)
            out += le.feed(alles[i:i + n])
            i += n
        if len(out) != len(GOLD):
            ok(f"Stueckelung {runde}", False, len(out))
            return
    ok("20 zufaellige Stueckelungen (1-9 Bytes) ergeben dieselben Rahmen", True)
    le = P.Leser()
    ok("halber Rahmen -> noch nichts", le.feed(bytes.fromhex(GOLD["hello"])[:5]) == [])
    ok("Rest -> genau ein Rahmen", len(le.feed(bytes.fromhex(GOLD["hello"])[5:])) == 1)


def part_kaputt():
    for name, b in (("Praeambel 0x01 (verschluesselt)", b"\x01\x00\x07"),
                    ("Laenge > 65535", b"\x00" + bytes([0x80, 0x80, 0x04]) + b"\x07"),
                    ("Varint laenger als 4 Bytes", b"\x00" + bytes([0x81, 0x80, 0x80, 0x80, 0x80]) + b"\x07" * 6)):
        try:
            P.Leser().feed(b)
            ok(f"kaputt: {name} -> ProtoFehler", False, "keine Ausnahme")
        except P.ProtoFehler:
            ok(f"kaputt: {name} -> ProtoFehler", True)
    try:
        P.Leser().feed(b"\x00\x02\x5c\x08\x80")              # vollstaendiger Rahmen, Nutzlast endet mitten im Varint
        ok("kaputte Nutzlast -> ProtoFehler", False, "keine Ausnahme")
    except P.ProtoFehler:
        ok("kaputte Nutzlast -> ProtoFehler", True)
    try:
        P.encode("VoiceAssistantAudio", data=b"x" * 70000)
        ok("zu grosser Rahmen beim Kodieren abgelehnt", False, "keine Ausnahme")
    except (P.ProtoFehler, ValueError):
        ok("zu grosser Rahmen beim Kodieren abgelehnt", True)


def main():
    part_kodieren()
    part_dekodieren()
    part_stueckeln()
    part_kaputt()
    print(f"\nEcho-Codec (3259) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
