# AiResumeCreator

Personal résumé source and tooling: LaTeX lives in `latex_resume/`, compiled PDFs are written to `pdf_resume/`, and helper scripts live under `scripts/`.

## Layout

| Path | Purpose |
|------|---------|
| `latex_resume/` | `.tex` sources (e.g. `resume.tex`) |
| `pdf_resume/` | Generated PDFs (same basename as the `.tex` file) |
| `scripts/compile-resume.sh` | Compile in a temp dir, copy only the PDF into `pdf_resume/` |
| `scripts/install-resume-deps.sh` | Install common LaTeX packages for BasicTeX (TeX Live) |

## Prerequisites

- A TeX distribution with **`pdflatex`** on your `PATH` (e.g. [MacTeX](https://tug.org/mactex/) or [BasicTeX](https://tug.org/mactex/morepackages.html)).
- On macOS, if the terminal does not see `pdflatex`, either open a new shell after install or run `eval "$(/usr/libexec/path_helper)"`. The compile script also prepends `/Library/TeX/texbin` when that binary exists but is missing from `PATH`.

## First-time LaTeX packages (BasicTeX)

BasicTeX is minimal; the first build may fail on missing `.sty` files. From the repo root:

```bash
bash scripts/install-resume-deps.sh
```

Or install packages one-by-one as `pdflatex` reports them (e.g. `sudo tlmgr install preprint` for `fullpage.sty`).

## Compile a résumé

```bash
cd /path/to/AiResumeCreator
./scripts/compile-resume.sh resume
```

- Reads `latex_resume/resume.tex`
- Writes `pdf_resume/resume.pdf`
- Opens the PDF on macOS (`open`).

Pass another basename if you add more files under `latex_resume/` (e.g. `./scripts/compile-resume.sh other` → `latex_resume/other.tex` → `pdf_resume/other.pdf`).

### Docker (optional)

If `pdflatex` is not installed locally but Docker is running:

```bash
USE_DOCKER=1 ./scripts/compile-resume.sh resume
```

The first run may pull a large TeX Live image.

## Git

- Track `latex_resume/*.tex` and scripts as you like.
- `pdf_resume/*.pdf` is a build output; commit it only if you want the PDF version-controlled (otherwise add `pdf_resume/*.pdf` to `.gitignore`).
