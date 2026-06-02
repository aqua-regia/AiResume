# AiResumeCreator

Tailor your LaTeX resume per job: paste a JD, get analysis, generate `resume_<company>_<role>.tex` + PDF, track applications in SQLite.

## Screenshots

### Discover / job feed

![Discover and job feed UI](assets/ui-discover.png)

### Resume workspace

![Resume workspace UI](assets/ui-workspace.png)

### Metrics dashboard

![Metrics dashboard UI](assets/ui-metrics.png)

## Repo layout

```
base/resume.tex              # Master resume (source of truth)
latex_resume/resume.tex      # Synced copy for legacy compile path
pdf_resume/resume.pdf        # Base PDF output

config/                      # **All user-editable inputs** — see config/README.md, config/DEEPSEEK_API_USAGE.md (billing)
  match_criteria.json        # Crawl filters, score caps, adjacent skills
  crawl_sources.json         # Job boards to crawl
  crawl_urls.json            # URL overrides for portals
  candidate_profile.md       # DeepSeek scoring narrative
  experience.json            # Tagged bullets for resume tailoring
  profile.md, cover-letter-notes.md, resume_feedback_notes.md
  prompts/                   # LLM system/user templates
  job_context/               # Per-job feedback JSON (app-generated)

variants/latex/                # Generated tailored .tex files
variants/pdf/                  # Generated tailored PDFs
jobs/                          # Saved JD markdown per slug

applications/
  companies-to-apply.md      # Target company list (manual)

app/                           # Web UI + API (FastAPI)
data/app.db                    # Applications database (gitignored)

cover-letter/                  # Company-specific cover letters (manual)
scripts/
  compile-resume.sh            # Build PDFs
  run-app.sh                   # Start UI
```

## Quick start

### 1. Install Python deps + run UI

```bash
chmod +x scripts/run-app.sh scripts/compile-resume.sh
./scripts/run-app.sh
```

Open **http://127.0.0.1:8765**

### 2. Compile base resume PDF

```bash
./scripts/compile-resume.sh resume
```

Requires `pdflatex` (BasicTeX) or `USE_DOCKER=1 ./scripts/compile-resume.sh resume`.

### 3. Tailor for a job

1. **New job** tab → paste **job link** → **Fetch from link** (fills company, role, JD)  
2. Or enter company / role / JD manually  
3. **Analyze JD** → see crypto/founding/AWS/languages/relocation/salary signals  
3. **Generate resume + PDF** → `variants/latex/<slug>.tex` + PDF (same job link overwrites)  
4. **Apply feedback & regenerate** → saves `config/job_context/<slug>.json`, updates resume, re-scores match  
5. **PDF preview** on the right — Bring front / Send back  
6. **Job link = unique key** (UTM params stripped)  
7. **Applications** tab → applied date, company email, status  

### Optional: Discover tab (job crawler)

Discovered jobs are stored in SQLite (`data/app.db`). **Run crawl** walks each enabled board in **Job boards**, finds listings, then fetches and saves new backend/Web3 software roles.

| Board | How it is crawled |
|-------|-------------------|
| [relocate.me](https://relocate.me) | `/international-jobs` pages (relocation-friendly tech roles) |
| [web3.career](https://web3.career) | Category pages (`backend-jobs`, `blockchain-jobs`) |
| Greenhouse / Lever / Ashby | Public ATS APIs (add via **+ Add job board**) |

Configure boards in the Discover tab or [`config/crawl_sources.json`](config/crawl_sources.json). Env: `CRAWL_MAX_JOBS_PER_RUN`, `CRAWL_RELOCATE_MAX_PAGES`, `CRAWL_WEB3_MAX_PAGES`, `CRAWL_WEB3_CATEGORIES`. Full index: [`config/README.md`](config/README.md).

### Optional: OpenAI for richer JD analysis

```bash
cp .env.example .env
# set OPENAI_API_KEY=...
```

## Application database fields

| Field | Description |
|-------|-------------|
| `job_link` | URL |
| `applied_date` | ISO date |
| `company_email` | Recruiter / HR contact |
| `status` | draft → analyzed → generated → applied → … |
| `jd_path` | `jobs/<slug>.md` |
| `resume_tex_path` / `resume_pdf_path` | Variant outputs |

## How matching works

**Targeting config (edit this first):** [`config/match_criteria.json`](config/match_criteria.json) — crawl title include/exclude lists, web3 board filters, role gate, and post-analyze score caps. Set `crawl.accept_any_nonempty_title` to `false` to filter listings at crawl time (default `true` keeps all titled rows for downstream scoring). Narrative scoring rules for the LLM stay in [`config/candidate_profile.md`](config/candidate_profile.md).

**Dual match scores:** After **Analyze JD**, the UI shows **rules / DeepSeek** (e.g. `62/71%`). **Rules** applies static caps from `match_criteria.json` (language gaps, location, DevOps title, etc.). **DeepSeek** runs a second pass (`prompts/score_match.*`, temperature 0) that parses OR-language requirements (e.g. Java/Python/Go/C++) against your profile. Disable the second pass with `MATCH_DEEPSEEK_SCORE=0` in `.env`.

`config/experience.json` tags bullets (e.g. `golang`, `protobuf`, `javascript`, `aws`, `ecs`).  
**Analyze JD** sends the full job description and `base/resume.tex` to **DeepSeek** (OpenAI-compatible; set `DEEPSEEK_API_KEY` in `.env`). Match %, stack gaps, and hard requirements come from the API, then local caps from `match_criteria.json` adjust the score.  
The generator still uses keyword tags from that analysis to pick bullets.

**Examples:**

- JD mentions **Go / protobuf / HFT** → emphasizes CoinSwitch Go/gRPC/matching-engine bullet  
- JD mentions **JavaScript / Node** → emphasizes Kelp reward distribution in JavaScript  
- JD mentions **AWS / ECS** → emphasizes ECS autoscaling + DB proxy bullets  

Edit `config/experience.json` in the UI **Context** tab or on disk. API index: `GET /api/user-config`.

## Fetch from link

Uses **HTTP** first; for **Rippling**, **Greenhouse**, **Lever**, and other JS-rendered ATS pages it automatically uses **Playwright** (headless Chromium) so the full job description loads like in your browser.

```bash
./scripts/install-browser-deps.sh   # once, after pip install
```

Set `JOB_FETCH_BROWSER=always` in `.env` to always use the browser, or `never` to disable.

Then **DeepSeek** extracts structured tech requirements (languages, DBs, domain, years — not generic “drive complex projects” copy).

LinkedIn and login-walled pages may still need a manual JD paste.

## Planned (not built yet)
- Auto-detect Senior / Staff / Lead  
- Cover letter generation from `config/cover-letter-notes.md`  
- Auto-apply + email tracking  

## Your prep plan

Keep interview prep outside this repo (your own plan). This repo is **apply + tailor + track** only.
