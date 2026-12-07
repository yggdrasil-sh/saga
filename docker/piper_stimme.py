"""Stimme fuer Piper (Bugs-DB 3261) beim Bau holen: feste Revision, sha256 geprueft. Aufruf: piper_stimme.py <zielordner>.
Stimme de_DE-thorsten-medium (rhasspy/piper-voices, Datensatz Thorsten-Voice, CC0)."""
import hashlib
import os
import sys
import urllib.request

REV = "7e394cbe8861b97c4b4bccbae60f2ce57dcd916f"
NAME = "de_DE-thorsten-medium"
BASIS = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REV}/de/de_DE/thorsten/medium/{NAME}"
DATEIEN = ((".onnx", "fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f"),
           (".onnx.json", "e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9"))

ziel = sys.argv[1]
os.makedirs(ziel, exist_ok=True)
for ext, sha in DATEIEN:
    d = urllib.request.urlopen(BASIS + ext, timeout=120).read()
    if hashlib.sha256(d).hexdigest() != sha:
        sys.exit(f"Pruefsumme falsch: {NAME}{ext}")
    with open(os.path.join(ziel, NAME + ext), "wb") as f:
        f.write(d)
print("stimme ok", NAME)
