#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$SCRIPT_DIR/.venv/bin/marginnotes" ]; then
  APP_DIR="$SCRIPT_DIR"
elif [ -x "$HOME/ai-portfolio/margin-notes/.venv/bin/marginnotes" ]; then
  APP_DIR="$HOME/ai-portfolio/margin-notes"
else
  echo "Error: Could not find Margin Notes .venv in $SCRIPT_DIR or $HOME/ai-portfolio/margin-notes."
  echo "Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e ."
  read -r -p "Press Enter to close..."
  exit 1
fi

cd "$APP_DIR"
echo "Launching Margin Notes Desktop Control App from $APP_DIR ..."
exec .venv/bin/marginnotes app
