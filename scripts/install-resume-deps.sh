#!/usr/bin/env bash
# Install LaTeX packages needed for resume.tex (BasicTeX / TeX Live).
# Run once after installing BasicTeX: bash scripts/install-resume-deps.sh

set -euo pipefail

if ! command -v tlmgr >/dev/null 2>&1; then
  if [[ -x /Library/TeX/texbin/tlmgr ]]; then
    export PATH="/Library/TeX/texbin:$PATH"
  fi
fi

if ! command -v tlmgr >/dev/null 2>&1; then
  echo "tlmgr not found. Install BasicTeX or MacTeX first." >&2
  exit 1
fi

echo "Updating tlmgr (may ask for your password)…"
sudo tlmgr update --self

echo "Installing packages used by this resume template…"
# tex-gyre ships tgheros.sty (\usepackage{tgheros}); the old standalone
# "tgheros" tlmgr package is gone in TeX Live 2026+.
sudo tlmgr install \
  preprint \
  titlesec \
  marvosym \
  enumitem \
  hyperref \
  fancyhdr \
  babel-english \
  tools \
  fontawesome5 \
  fira \
  fontaxes \
  tex-gyre \
  xcolor

echo "Done. Run: ./scripts/compile-resume.sh"
