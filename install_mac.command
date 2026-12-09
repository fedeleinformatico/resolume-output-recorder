#!/bin/zsh
# Crea l'ambiente Python locale (.venv) e installa le librerie.
cd "$(dirname "$0")" || exit 1
python3 -m venv .venv || exit 1
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements-mac.txt || exit 1
if ! command -v ffmpeg >/dev/null && [ ! -x bin/ffmpeg ]; then
  echo "\nATTENZIONE: ffmpeg non trovato. Installarlo con: brew install ffmpeg"
fi
echo "\nFatto. Avviare ArenaRecorder.command"
