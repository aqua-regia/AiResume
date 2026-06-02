#!/usr/bin/env bash
# Start AiResumeCreator web UI
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
if command -v python3.12 >/dev/null 2>&1; then
  PYTHON=python3.12
elif command -v python3.11 >/dev/null 2>&1; then
  PYTHON=python3.11
fi

if [[ ! -d .venv ]]; then
  "$PYTHON" -m venv .venv
  .venv/bin/pip install -U pip -q
  .venv/bin/pip install -q -r requirements.txt
fi

# Optional: Chromium for Rippling / JS job pages
if ! .venv/bin/python -c "from playwright.sync_api import sync_playwright" 2>/dev/null; then
  echo "Tip: ./scripts/install-browser-deps.sh — needed for Rippling & other JS job pages"
fi

export PYTHONPATH="$ROOT"
echo "Open http://127.0.0.1:${PORT:-8765}"
exec .venv/bin/python -m app.main
