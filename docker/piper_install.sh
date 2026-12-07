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
# espeak-ng: Aussprachewoerterbuecher nur fuer Deutsch (Stimme) und Englisch (englische Woerter im Text); Stimmen/Sprachdefinitionen bleiben
for f in piper_tts/espeak-ng-data/*_dict; do
  case "$f" in */de_dict|*/en_dict) ;; *) rm -f "$f" ;; esac
done
# Rauchprobe: Programm importierbar, Phonemisierung deutsch und englisch (ohne Stimme)
PYTHONPATH="$LIB" python - <<'PY'
import onnxruntime
from piper_tts import PiperVoice  # noqa: F401
from piper_tts.phonemize_espeak import EspeakPhonemizer
p = EspeakPhonemizer()
for v, t in (("de", "Hallo Welt, wie geht es dir?"), ("en-us", "Hello world")):
    r = p.phonemize(v, t)
    assert r and r[0], v
print("piper ok", onnxruntime.__version__)
PY
find "$LIB" -name __pycache__ -type d -prune -exec rm -rf {} +
du -sm "$LIB"
