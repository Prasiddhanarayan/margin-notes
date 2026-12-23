#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x ".venv/bin/marginnotes" ]; then
  echo "Error: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e ."
  read -r -p "Press Enter to close..."
  exit 1
fi
exec .venv/bin/marginnotes app
