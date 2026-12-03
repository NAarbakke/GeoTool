#!/usr/bin/env bash
# One-time setup (macOS/Linux): creates .venv, installs requirements and GeoPlots itself.
# This is the only step that uses the network; everything afterwards runs offline.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    PY="$c"; break
  fi
done
[ -n "$PY" ] || { echo "Python 3.10 or newer is required." >&2; exit 1; }
echo "Using $($PY --version) ($PY)"

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e .
.venv/bin/python -m pip install pytest || true

echo
echo "Done. Try:"
echo "  .venv/bin/python -m geoplots render configs/examples/india.toml"
echo "  .venv/bin/python -m pytest -q"
