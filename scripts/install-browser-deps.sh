#!/usr/bin/env bash
# Install Playwright + Chromium for JS job pages (Rippling, etc.)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
if [[ -d .venv ]]; then
  PYTHON=".venv/bin/python"
fi

"$PYTHON" -m pip install -q playwright
"$PYTHON" -m playwright install chromium
echo "Playwright Chromium ready. JOB_FETCH_BROWSER=auto (default) will use it for Rippling and similar sites."
