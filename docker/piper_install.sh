#!/bin/sh
# Piper fuer die Ersatzstimme (Bugs-DB 3261) ins Image: Pakete mit festen Hashes nach /opt/piper/lib, danach schlank machen.
# Die STIMME ist nicht im Image - Saga laedt sie, wenn ein Admin Piper einschaltet (saga/server_piper.py).
# Gemessen (amd64): 131 MB -> 41 MB. Entfernt werden nur Teile, die Saga nicht braucht; die Lizenzdateien bleiben.
set -eu
LIB=/opt/piper/lib
pip install --no-cache-dir --require-hashes --only-binary=:all: --no-deps --target "$LIB" -r /tmp/requirements-piper.txt
cd "$LIB"
find . -name __pycache__ -type d -prune -exec rm -rf {} +
rm -rf bin
# onnxruntime: libonnxruntime.so (C-Schnittstelle, 35 MB) braucht die Python-Anbindung nicht (onnxruntime_pybind11_state ist eigenstaendig);
# Werkzeuge, Quantisierung, Transformer-Hilfen sind fuers Sprechen unnoetig
rm -f onnxruntime/capi/libonnxruntime.so.* onnxruntime/capi/libonnxruntime_providers_shared.so
rm -rf onnxruntime/tools onnxruntime/quantization onnxruntime/transformers onnxruntime/datasets
# piper_tts: Modelle und Daten fuer Hebraeisch, Arabisch (Tashkeel), Litauisch und das Training; die Python-Dateien bleiben (Importe)
rm -f piper_tts/hebrew/nakdimon.onnx piper_tts/tashkeel/model.onnx piper_tts/lithuanian/lt_kirciai.tsv
rm -rf piper_tts/train piper_tts/templates piper_tts/img
# espeak-ng: Aussprachewoerterbuecher fuer Deutsch (Stimme) und Englisch (englische Woerter im Text), dazu die kleinen fuer
# Schriften, die ohne eigenes Woerterbuch stumm wegfielen (Griechisch, Hindi, Koreanisch, Armenisch, Georgisch; ~0,4 MB,
# Pruefung 08.12.); die grossen (zh, ru, ...) weg - Saetze mit solchen Woertern klangen mit und ohne gleich
for f in piper_tts/espeak-ng-data/*_dict; do
  case "$f" in */de_dict|*/en_dict|*/el_dict|*/hi_dict|*/ko_dict|*/hy_dict|*/ka_dict) ;; *) rm -f "$f" ;; esac
done
# Rauchprobe: Programm importierbar, Phonemisierung deutsch und englisch (ohne Stimme). Scheitert sie (z. B. arm64 unter QEMU,
# kuenftiges numpy), faellt nur Piper weg - das Image entsteht trotzdem (sonst bekaeme kein Server mehr ein Update);
# Admin > KI zeigt dann "In diesem Image ist Piper nicht enthalten" und es bleibt beim Fehlerton.
if ! PYTHONPATH="$LIB" python - <<'PY'
import onnxruntime
from piper_tts import PiperVoice  # noqa: F401
from piper_tts.phonemize_espeak import EspeakPhonemizer
p = EspeakPhonemizer()
for v, t in (("de", "Hallo Welt, wie geht es dir?"), ("en-us", "Hello world")):
    r = p.phonemize(v, t)
    assert r and r[0], v
print("piper ok", onnxruntime.__version__)
PY
then
  echo "WARNUNG: Rauchprobe Piper gescheitert - Piper wird aus dem Image entfernt (Ersatzstimme nicht verfuegbar)" >&2
  cd / && rm -rf "$LIB"
  exit 0
fi
find "$LIB" -name __pycache__ -type d -prune -exec rm -rf {} +
du -sm "$LIB"
