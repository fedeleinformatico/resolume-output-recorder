#!/bin/zsh
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Lanciare prima install_mac.command"
  exit 1
fi
exec .venv/bin/python arena_rec_gui.py
