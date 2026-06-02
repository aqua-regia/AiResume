#!/usr/bin/env bash
# Compile latex_resume/<name>.tex → pdf_resume/<name>.pdf (macOS).
# All LaTeX side-effects (.aux, .log, .out, etc.) stay in a temp dir; only the PDF
# is written under pdf_resume/. Stale aux files next to the source or PDF dirs are removed.
#
# Usage:
#   ./scripts/compile-resume.sh <name>
#   ./scripts/compile-resume.sh resume          # base/resume.tex → pdf_resume/resume.pdf
#   ./scripts/compile-resume.sh --variant <slug>   # variants/latex/<slug>.tex → variants/pdf/<slug>.pdf
#   USE_DOCKER=1 ./scripts/compile-resume.sh resume
#
# Base:     <repo>/base/resume.tex  (also latex_resume/resume.tex)
# Variants: <repo>/variants/latex/  →  <repo>/variants/pdf/
#
# Local TeX: install BasicTeX or MacTeX, then ensure pdflatex is on PATH
#   brew install --cask basictex
#   eval "$(/usr/libexec/path_helper)"
#   # if the first build complains about a missing package: sudo tlmgr install <name-from-log>

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VARIANT_MODE=0
LATEX_DIR="$ROOT/latex_resume"
PDF_DIR="$ROOT/pdf_resume"

if [[ "${1:-}" == "--variant" ]]; then
  VARIANT_MODE=1
  shift
  LATEX_DIR="$ROOT/variants/latex"
  PDF_DIR="$ROOT/variants/pdf"
fi

if [[ $# -lt 1 ]] || [[ -z "${1:-}" ]]; then
  echo "usage: $0 <name> | $0 --variant <slug>" >&2
  exit 1
fi

raw="${1%.tex}"
BASE="$(basename "$raw")"
if [[ "$BASE" == "." ]] || [[ "$BASE" == ".." ]]; then
  echo "error: invalid name: $1" >&2
  exit 1
fi

if [[ "$VARIANT_MODE" == "0" ]] && [[ "$BASE" == "resume" ]] && [[ -f "$ROOT/base/resume.tex" ]]; then
  TEX_SRC="$ROOT/base/resume.tex"
  mkdir -p "$ROOT/pdf_resume"
  PDF_DEST="$ROOT/pdf_resume/$BASE.pdf"
else
  TEX_SRC="$LATEX_DIR/$BASE.tex"
  PDF_DEST="$PDF_DIR/$BASE.pdf"
fi

mkdir -p "$LATEX_DIR" "$PDF_DIR"

# BasicTeX/MacTeX install to /Library/TeX/texbin, but Cursor and some non-login
# shells do not load /etc/paths.d, so `pdflatex` is missing from PATH even when installed.
if ! command -v pdflatex >/dev/null 2>&1 && [[ -x /Library/TeX/texbin/pdflatex ]]; then
  export PATH="/Library/TeX/texbin:$PATH"
  echo 'Using TeX at /Library/TeX/texbin (add it to PATH permanently, or run: eval "$(/usr/libexec/path_helper)")' >&2
fi

if [[ ! -s "$TEX_SRC" ]]; then
  echo "error: source missing or empty: $TEX_SRC" >&2
  echo "  Create or move your LaTeX file there, then retry." >&2
  exit 1
fi

remove_stale_build_artifacts() {
  for d in "$LATEX_DIR" "$PDF_DIR"; do
    [[ -d "$d" ]] || continue
    rm -f \
      "$d/$BASE.aux" \
      "$d/$BASE.log" \
      "$d/$BASE.out" \
      "$d/$BASE.toc" \
      "$d/$BASE.pdflatex.log" \
      "$d/$BASE.synctex.gz" \
      "$d/$BASE.fls" \
      "$d/$BASE.fdb_latexmk" \
      "$d/$BASE.bbl" \
      "$d/$BASE.blg" \
      2>/dev/null || true
  done
}

run_pdflatex_in_tmp() {
  local work="$1"
  local cap="$work/pdflatex-capture.log"
  if ! (
    cd "$work" && pdflatex -interaction=nonstopmode -halt-on-error -synctex=0 "$BASE.tex" >"$cap" 2>&1
  ); then
    echo "pdflatex failed. Last 50 lines of $cap:" >&2
    tail -50 "$cap" >&2
    echo "" >&2
    echo "Hints (BasicTeX often needs extra packages):" >&2
    if grep -q "fullpage.sty' not found" "$cap" 2>/dev/null; then
      echo "  fullpage.sty →  sudo tlmgr install preprint" >&2
    fi
    echo "  Or install the full set for this repo:  bash \"$ROOT/scripts/install-resume-deps.sh\"" >&2
    exit 1
  fi
}

build_pdf_in_temp_and_copy() {
  local use_docker="${1:-0}"
  local tmp
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/resume_tex.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  cp "$TEX_SRC" "$tmp/$BASE.tex"

  if [[ "$use_docker" == "1" ]]; then
    local image="${TEXLIVE_IMAGE:-texlive/texlive:latest}"
    local cap="$tmp/docker-pdflatex.log"
    echo "Using Docker image: $image (first run may download several GB)…"
    if ! docker run --rm \
      -v "$tmp:/work" \
      -w /work \
      "$image" \
      pdflatex -interaction=nonstopmode -halt-on-error -synctex=0 "$BASE.tex" >"$cap" 2>&1; then
      echo "Docker pdflatex failed. Last 50 lines of $cap:" >&2
      tail -50 "$cap" >&2
      exit 1
    fi
    if ! docker run --rm \
      -v "$tmp:/work" \
      -w /work \
      "$image" \
      pdflatex -interaction=nonstopmode -halt-on-error -synctex=0 "$BASE.tex" >>"$cap" 2>&1; then
      echo "Docker pdflatex (pass 2) failed. Last 50 lines of $cap:" >&2
      tail -50 "$cap" >&2
      exit 1
    fi
  else
    run_pdflatex_in_tmp "$tmp"
    run_pdflatex_in_tmp "$tmp"
  fi

  if [[ ! -f "$tmp/$BASE.pdf" ]]; then
    echo "error: pdflatex finished but $BASE.pdf was not produced." >&2
    exit 1
  fi
  cp "$tmp/$BASE.pdf" "$PDF_DEST"
  remove_stale_build_artifacts
  trap - EXIT
  rm -rf "$tmp"
}

if command -v pdflatex >/dev/null 2>&1; then
  build_pdf_in_temp_and_copy 0
elif [[ "${USE_DOCKER:-}" == "1" ]] || [[ "${USE_DOCKER:-}" == "yes" ]]; then
  if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "Docker is not running or not available." >&2
    exit 1
  fi
  build_pdf_in_temp_and_copy 1
else
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    echo "pdflatex not on PATH. Docker is available — retry with:"
    echo "  USE_DOCKER=1 $0 $BASE"
    echo ""
  fi
  echo "pdflatex not found."
  echo ""
  echo "Option A — install TeX on this Mac (recommended):"
  echo "  brew install --cask basictex"
  echo "  # enter your Mac password when prompted, then restart the terminal or run:"
  echo "  eval \"\$(/usr/libexec/path_helper)\""
  echo "  # if the first build complains about a missing package:"
  echo "  sudo tlmgr install <package-name>"
  echo "  # or install common packages for this repo's resume.tex:"
  echo "  bash \"$ROOT/scripts/install-resume-deps.sh\""
  echo ""
  echo "Option B — full MacTeX without GUI apps (large; fewer missing packages):"
  echo "  # Homebrew allows only one of basictex vs mactex-no-gui:"
  echo "  brew uninstall --cask basictex   # if BasicTeX is already installed"
  echo "  brew install --cask mactex-no-gui"
  echo ""
  echo "Option C — Docker (start Docker Desktop), then:"
  echo "  USE_DOCKER=1 $0 $BASE"
  exit 1
fi

echo "Built: $PDF_DEST ($TEX_SRC → $PDF_DEST)"

if [[ "${OPEN_PDF:-1}" == "1" ]]; then
  if [[ "$(uname)" == "Darwin" ]]; then
    open "$PDF_DEST" 2>/dev/null || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$PDF_DEST" 2>/dev/null || true
  fi
fi
