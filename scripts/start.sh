#!/usr/bin/env bash
# Start PROMETHEUS Mission Control and open it in the browser.
# Objectives keep running when the browser is closed. Stop with Ctrl-C; unfinished work resumes on next start.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo "Run scripts/setup.sh first."; exit 1; }
mkdir -p var/logs
echo "Logs: var/logs/server.log"
exec .venv/bin/python -m prometheus serve --open "$@" 2>&1 | tee -a var/logs/server.log
