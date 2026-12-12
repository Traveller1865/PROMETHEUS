#!/usr/bin/env bash
# Run the test suite with temporary workspaces where the Docker VM can see them.
# On macOS, Colima shares only $HOME with its VM, while the default TMPDIR (/var/folders/...) is outside it. Sandboxed
# jobs there see an empty workspace, so the code-execution tests fail. This is an environment fact, not a code fault.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p var/tmp
export TMPDIR="$PWD/var/tmp"
if [ "$(uname)" = Darwin ] && ! docker info >/dev/null 2>&1; then
  echo "note: no Docker daemon (start Colima). Code execution is refused, so test_core_benchmark_no_regressions will fail." >&2
fi
exec .venv/bin/python -m pytest -q "$@"
