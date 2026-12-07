"""Attrappe der Anthropic-Messages-API fuer tests/raumdisplay_sprache.py (Bugs-DB 2961, saga/raum_ki.py). Lauscht nur auf
127.0.0.1 (Port argv[1], Standard 18298), Schluessel argv[2] (x-api-key oder Authorization: Bearer; mehrere mit Komma
getrennt, 2963). Speichert nichts auf der Platte. Erwartete API-Version VERSION (2026-10-21, SDK 2.x seit 3004).

POST /v1/messages spielt geskriptete Antworten (Warteschlange, POST /_skript {"antworten": [...]}, ersetzt sie) - ohne
Skript: end_turn "OK.". Eintraege:
  {"content": [...], "stop_reason": "end_turn"|"tool_use"|"max_tokens"|"refusal"}   Nachricht; tool_use ohne id bekommt
      eine; vor den Inhalt setzt die Attrappe immer einen thinking-Block (leer wie display "omitted", mit Signatur), ausser
      "ohne_denken": true; "usage": {...} ersetzt einzelne Nutzungszahlen (Standard 120 ein, 30 aus, Cache 0)
  {"status": 429|500|401|529, "retry_after": "0", "nicht_wiederholen": bool}        Fehler im API-Format (x-should-retry: false)
      dazu optional "typ" (error.type), "nachricht" (error.message, z. B. eine Meldung, die Teile der Anfrage zitiert) und
      "error_code" (error.details.error_code, z. B. enforced_spend_limit_reached)
  {"warten": 3.5}                                                                     vorher warten (Zeitlimit)
Strom (3260): fragt der Client mit "stream": true (raum_ki seit 3260 immer), kommt dieselbe Nachricht als Server-Sent Events
(message_start, je Block content_block_start/delta/stop, message_delta, message_stop) - zusammengesetzt byte-gleich mit dem,
was die Attrappe als geliefert merkt. Zeiten je Eintrag (Feldtest-nah): "erstes_s" (vor dem ersten Block), "denken_s" (im
thinking-Block), "tokens_s" (Text-Tokens je Sekunde, ein Token = 4 Zeichen; Standard: ohne Pause). "abbruch_nach": nach so
vielen Zeichen Text ein error-Ereignis (overloaded_error) mitten im Strom, danach Ende. Ohne "stream" wartet die Attrappe
dieselbe Zeit am Stueck (Vergleich mit dem Stand vor 3260).
Jede Anfrage wird GEPRUEFT (Verstoesse in GET /_fehler, mit Nummer der Anfrage):
  - model gesetzt; output_config == {"effort": "low"} (Haiku; sonst "medium" - Router 3260); kein "thinking" (Haiku 5.5 denkt adaptiv, budget_tokens -> 400);
    tool_choice fehlt oder auto; max_tokens >= 1024; anthropic-version == VERSION; Schluessel stimmt (sonst 401); genau
    EIN Zugang (nie x-api-key und Authorization zugleich, 3004); keine temperature/top_p/top_k (2026-10-21: immer 400)
  - tools: strict true auf oberster Ebene, input_schema object mit additionalProperties false und required = alle
    Eigenschaften (auch verschachtelt); Namen eindeutig
  - system: Liste, cache_control ephemeral am letzten Block
  - messages: beginnt mit user, endet mit user (keine Prefill-Nachricht); auf jede assistant-Nachricht mit tool_use folgt
    EINE user-Nachricht, die fuer jede tool_use-ID ein tool_result hat (tool_result-Bloecke zuerst), keine verwaisten
    tool_result
  - jede assistant-Nachricht im Verlauf ist byte-gleich (JSON) eine, die die Attrappe vorher geliefert hat - auch die
    thinking-Bloecke mit Signatur (nichts herausgeschnitten, nichts umgeschrieben)
  - 2026-10-21 (3004): kein document-Block direkt in einer assistant-Nachricht, kein text-Block mit nicht leeren
    citations in einer user-Nachricht (auch in tool_result/search_result) - die echte API antwortet darauf mit 400
GET /_anfragen -> [{body, kopf: {x-api-key: bool, authorization: bool, bearer: bool, anthropic-version}, schluessel:
Nummer in argv[2] oder null}]; POST /_reset.
POST /_bekannt {"content": [...]} meldet eine assistant-Nachricht an, die der Server selbst in den Verlauf legt
(Schnellweg ohne Modell, Bugs-DB 2964)."""
import json
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18298
KEYS = (sys.argv[2] if len(sys.argv) > 2 else "sk-ant-test").split(",")     # mehrere mit Komma (2963: eigene Schluessel)
VERSION = "2026-10-21"                                                        # anthropic-version des SDK 2.x (3004)
STATE = {"skript": [], "anfragen": [], "fehler": [], "geliefert": set(), "n": 0}
LOCK = threading.Lock()


def _norm(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


def _schema_ok(s, pfad, fehler):
    if not isinstance(s, dict):
        fehler.append(f"{pfad}: Schema kein Objekt")
        return
    if s.get("type") == "object":
        props = s.get("properties") or {}
        if s.get("additionalProperties") is not False:
            fehler.append(f"{pfad}: additionalProperties nicht false")
        if sorted(s.get("required") or []) != sorted(props):
            fehler.append(f"{pfad}: required unvollstaendig")
        for k, v in props.items():
            _schema_ok(v, f"{pfad}.{k}", fehler)
    elif s.get("type") == "array":
        _schema_ok(s.get("items"), pfad + "[]", fehler)


def _zitiert(blocks):
    """text-Bloecke mit nicht leeren citations, auch in tool_result- und search_result-Inhalten (2026-10-21: 400)."""
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and b.get("citations"):
            return True
        if b.get("type") in ("tool_result", "search_result") and _zitiert(b.get("content")):
            return True
    return False


def pruefen(body, hdr):
    f = []
    if not isinstance(body.get("model"), str) or not body["model"]:
        f.append("model fehlt")
    # 3260 Router: das Modell fuer schwere Fragen (kein Haiku) laeuft mit effort medium
    soll = {"effort": "low"} if "haiku" in str(body.get("model")) else {"effort": "medium"}
    if body.get("output_config") != soll:
        f.append(f"output_config {body.get('output_config')!r}")
    if "thinking" in body:
        f.append(f"thinking gesetzt {body['thinking']!r}")
    if "tool_choice" in body and body["tool_choice"] != {"type": "auto"}:
        f.append(f"tool_choice {body['tool_choice']!r}")
    if not isinstance(body.get("max_tokens"), int) or body["max_tokens"] < 1024:
        f.append(f"max_tokens {body.get('max_tokens')!r}")
    for k in ("temperature", "top_p", "top_k"):
        if k in body:
            f.append(f"{k} gesetzt")
    if hdr.get("anthropic-version") != VERSION:
        f.append(f"anthropic-version {hdr.get('anthropic-version')!r} statt {VERSION}")
    if "x-api-key" in hdr and "authorization" in hdr:
        f.append("zwei Zugaenge (x-api-key und Authorization)")
    if "authorization" in hdr and not hdr["authorization"].startswith("Bearer "):
        f.append("Authorization ohne Bearer")
    names = []
    for tl in body.get("tools") or []:
        names.append(tl.get("name"))
        if tl.get("strict") is not True:
            f.append(f"Werkzeug {tl.get('name')}: strict fehlt")
        sch = tl.get("input_schema") or {}
        if sch.get("type") != "object":
            f.append(f"Werkzeug {tl.get('name')}: input_schema kein object")
        _schema_ok(sch, f"Werkzeug {tl.get('name')}", f)
    if len(names) != len(set(names)):
        f.append("Werkzeugnamen doppelt")
    sysb = body.get("system")
    if not isinstance(sysb, list) or not sysb or (sysb[-1] or {}).get("cache_control") != {"type": "ephemeral"}:
        f.append("system ohne cache_control am letzten Block")
    msgs = body.get("messages") or []
    if not msgs or msgs[0].get("role") != "user":
        f.append("messages beginnt nicht mit user")
    if msgs and msgs[-1].get("role") != "user":
        f.append("letzte Nachricht nicht user (Prefill)")
    offen = None
    for i, m in enumerate(msgs):
        c = m.get("content")
        blocks = c if isinstance(c, list) else [{"type": "text", "text": c}]
        if m.get("role") == "assistant" and any(b.get("type") == "document" for b in blocks if isinstance(b, dict)):
            f.append(f"messages[{i}]: document-Block in assistant-Nachricht")
        if m.get("role") == "user" and _zitiert(blocks):
            f.append(f"messages[{i}]: citations in user-Nachricht")
        if m.get("role") == "assistant":
            if offen:
                f.append(f"messages[{i}]: tool_use ohne tool_result davor")
            if _norm(blocks) not in STATE["geliefert"]:
                f.append(f"messages[{i}]: assistant-Nachricht nicht wie geliefert (veraendert/gekuerzt)")
            ids = [b.get("id") for b in blocks if b.get("type") == "tool_use"]
            offen = ids or None
        else:
            res = [b for b in blocks if b.get("type") == "tool_result"]
            if offen:
                if sorted(b.get("tool_use_id") for b in res) != sorted(offen):
                    f.append(f"messages[{i}]: tool_result passen nicht zu tool_use")
                if blocks[:len(res)] != res:
                    f.append(f"messages[{i}]: tool_result nicht zuerst")
            elif res:
                f.append(f"messages[{i}]: tool_result ohne tool_use")
            offen = None
    if offen:
        f.append("letztes tool_use ohne tool_result")
    return f


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj, extra=None):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        with LOCK:
            if self.path == "/_anfragen":
                return self._json(200, STATE["anfragen"])
            if self.path == "/_fehler":
                return self._json(200, STATE["fehler"])
        self._json(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if self.path == "/_reset":
            with LOCK:
                STATE.update(skript=[], anfragen=[], fehler=[], geliefert=set(), n=0)
            return self._json(200, {"ok": True})
        if self.path == "/_bekannt":
            # Schnellweg (2964): der Server legt seine Antwort ohne Modell als reine Text-Nachricht in den Verlauf - der
            # Test meldet genau diese Bloecke vorher an, damit die Byte-Pruefung fuer alles andere streng bleibt
            with LOCK:
                STATE["geliefert"].add(_norm(json.loads(raw or b"{}").get("content")))
            return self._json(200, {"ok": True})
        if self.path == "/_skript":
            with LOCK:
                STATE["skript"] = list(json.loads(raw or b"{}").get("antworten") or [])
            return self._json(200, {"ok": True})
        if self.path != "/v1/messages":
            return self._json(404, {"type": "error", "error": {"type": "not_found_error", "message": "not found"}})
        hdr = {k.lower(): v for k, v in self.headers.items()}
        nr_key = next((i for i, k in enumerate(KEYS) if hdr.get("x-api-key") == k or hdr.get("authorization") == "Bearer " + k), None)
        auth_ok = nr_key is not None
        try:
            body = json.loads(raw)
        except ValueError:
            return self._json(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "json"}})
        with LOCK:
            STATE["n"] += 1
            nr = STATE["n"]
            STATE["anfragen"].append({"body": body, "kopf": {"x-api-key": "x-api-key" in hdr, "authorization": "authorization" in hdr,
                                                             "bearer": hdr.get("authorization", "").startswith("Bearer "),
                                                             "anthropic-version": hdr.get("anthropic-version")},
                                     "schluessel": nr_key})
            for x in pruefen(body, hdr):
                STATE["fehler"].append(f"#{nr}: {x}")
            item = STATE["skript"].pop(0) if STATE["skript"] else {"content": [{"type": "text", "text": "OK."}], "stop_reason": "end_turn"}
        if not auth_ok:
            return self._json(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
        if item.get("warten"):
            time.sleep(float(item["warten"]))
        if item.get("status"):
            st = int(item["status"])
            typ = {429: "rate_limit_error", 401: "authentication_error", 529: "overloaded_error"}.get(st, "api_error")
            kopf = {"retry-after": str(item.get("retry_after", "0"))}
            if item.get("nicht_wiederholen"):
                kopf["x-should-retry"] = "false"
            typ = item.get("typ") or typ
            fe = {"type": typ, "message": item.get("nachricht") or "Attrappe"}
            if item.get("error_code"):
                fe["details"] = {"error_code": item["error_code"]}         # Ausgabengrenze (3032): error.details.error_code
            return self._json(st, {"type": "error", "error": fe, "request_id": "req_" + secrets.token_hex(8)}, kopf)
        content = []
        if not item.get("ohne_denken"):
            content.append({"type": "thinking", "thinking": "", "signature": "sig-" + secrets.token_hex(12)})
        for b in item.get("content") or []:
            b = dict(b)
            if b.get("type") == "tool_use" and not b.get("id"):
                b["id"] = "toolu_" + secrets.token_hex(8)
            if b.get("type") == "text":
                b.setdefault("citations", None)
            content.append(b)
        with LOCK:
            STATE["geliefert"].add(_norm(content))
        msg = {"id": "msg_" + secrets.token_hex(8), "type": "message", "role": "assistant", "model": body.get("model"),
               "content": content, "stop_reason": item.get("stop_reason", "end_turn"), "stop_sequence": None,
               "usage": dict({"input_tokens": 120, "output_tokens": 30, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
                             **(item.get("usage") or {}))}
        if msg["stop_reason"] == "refusal":
            msg["stop_details"] = {"type": "refusal", "category": None, "explanation": None}
        if body.get("stream") is True:
            return self._strom(msg, item)
        # ohne Strom (Stand vor 3260, Vorher-Messung): dieselben Zeiten am Stueck vor der Antwort
        n_txt = sum(len(b.get("text") or "") for b in content if b.get("type") == "text")
        time.sleep(float(item.get("erstes_s") or 0) + float(item.get("denken_s") or 0)
                   + (n_txt / 4 / float(item["tokens_s"]) if item.get("tokens_s") else 0))
        self._json(200, msg)

    def _sse(self, typ, d):
        self.wfile.write(f"event: {typ}\ndata: {json.dumps(dict(d, type=typ), ensure_ascii=False)}\n\n".encode())
        self.wfile.flush()

    def _strom(self, msg, item):
        """Dieselbe Nachricht als Strom (3260) - Zeiten aus dem Skript-Eintrag."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        start = dict(msg, content=[], stop_reason=None, stop_details=None, usage=dict(msg["usage"], output_tokens=1))
        start.pop("type", None)
        self._sse("message_start", {"message": dict(start, type="message")})
        if item.get("erstes_s"):
            time.sleep(float(item["erstes_s"]))
        tps = float(item.get("tokens_s") or 0)
        abbruch = item.get("abbruch_nach")
        gesendet = 0
        for i, b in enumerate(msg["content"]):
            if b["type"] == "thinking":
                self._sse("content_block_start", {"index": i, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
                if item.get("denken_s"):
                    time.sleep(float(item["denken_s"]))
                self._sse("content_block_delta", {"index": i, "delta": {"type": "signature_delta", "signature": b["signature"]}})
            elif b["type"] == "text":
                self._sse("content_block_start", {"index": i, "content_block": dict(b, text="")})
                txt = b.get("text") or ""
                for j in range(0, len(txt), 4):
                    if abbruch is not None and gesendet >= int(abbruch):
                        self._sse("error", {"error": {"type": "overloaded_error", "message": "Attrappe: Abbruch im Strom"}})
                        return
                    if tps:
                        time.sleep(1.0 / tps)
                    self._sse("content_block_delta", {"index": i, "delta": {"type": "text_delta", "text": txt[j:j + 4]}})
                    gesendet += len(txt[j:j + 4])
            elif b["type"] == "tool_use":
                self._sse("content_block_start", {"index": i, "content_block": dict(b, input={})})
                roh = json.dumps(b.get("input") or {}, ensure_ascii=False)
                h = len(roh) // 2
                for teil in (roh[:h], roh[h:]):
                    self._sse("content_block_delta", {"index": i, "delta": {"type": "input_json_delta", "partial_json": teil}})
            else:
                self._sse("content_block_start", {"index": i, "content_block": b})
            self._sse("content_block_stop", {"index": i})
        if abbruch is not None and gesendet >= int(abbruch):
            self._sse("error", {"error": {"type": "overloaded_error", "message": "Attrappe: Abbruch im Strom"}})
            return
        self._sse("message_delta", {"delta": {"stop_reason": msg["stop_reason"], "stop_sequence": None,
                                              "stop_details": msg.get("stop_details")}, "usage": msg["usage"]})
        self._sse("message_stop", {})


def main():
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
