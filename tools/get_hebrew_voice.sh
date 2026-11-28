#!/usr/bin/env bash
# Downloads Piper's natural Hebrew voice into voices/ and checks it arrived intact.
# Licence: the voice is trained on the SASPEECH recordings (openslr.org/134), whose licence
# allows NON-COMMERCIAL use only. For paid or commercial events use the robotic eSpeak voice.
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=https://huggingface.co/rhasspy/piper-voices/resolve/main/he/he_IL/saspeech/medium
NAME=he_IL-saspeech-medium
MD5=1365dd587ef7b1f774cc7fe0efdff5ff   # from rhasspy/piper-voices voices.json
mkdir -p voices
echo "Downloading the natural Hebrew voice (~60 MB). It may be used for NON-COMMERCIAL purposes only."
curl -fL --progress-bar -o "voices/$NAME.onnx.part" "$BASE/$NAME.onnx"
curl -fsL -o "voices/$NAME.onnx.json" "$BASE/$NAME.onnx.json"
curl -fsL -o "voices/$NAME.MODEL_CARD" "$BASE/MODEL_CARD"
if [ "$(md5sum "voices/$NAME.onnx.part" | cut -d' ' -f1)" != "$MD5" ]; then
  rm -f "voices/$NAME.onnx.part"
  echo "The download is damaged (checksum mismatch). Try again." >&2
  exit 1
fi
mv "voices/$NAME.onnx.part" "voices/$NAME.onnx"
echo "Done. Restart r1-web, then pick the natural voice in the Voice tab."
