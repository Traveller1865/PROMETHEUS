#!/usr/bin/env bash
# PROMETHEUS guided setup for Linux, macOS and WSL2. Run from anywhere: bash scripts/setup.sh
# It asks before every change. It never uses sudo and never changes system security settings.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is required and was not found."
  echo "  macOS: install from https://www.python.org/downloads/ or 'brew install python@3.12'"
  echo "  Ubuntu/Debian/WSL2: sudo apt install python3 python3-venv   (run it yourself; setup will not)"
  exit 1
fi
command -v git >/dev/null 2>&1 || echo "WARNING: git not found. The evolution engine (proposals) needs git; everything else works."

if [ ! -x .venv/bin/python ]; then
  read -r -p "?? Create a virtual environment in .venv and install PROMETHEUS's Python dependencies (fastapi, uvicorn, pydantic; about 30 MB from PyPI)? [y/N] " ans
  case "$ans" in y|Y|yes) ;; *) echo "Nothing changed."; exit 1;; esac
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -e .
fi
.venv/bin/python -m prometheus integrity --verify
exec .venv/bin/python -m prometheus setup "$@"
