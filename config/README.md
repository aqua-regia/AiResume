# User-editable configuration

All files you tune by hand for crawling, matching, scoring, and resume tailoring live under **`config/`**. Restart the app after edits unless you use the in-app Context or Prompts tabs (those save immediately).

**DeepSeek billing:** See **[`DEEPSEEK_API_USAGE.md`](DEEPSEEK_API_USAGE.md)** — every LLM call, what data is sent, size caps, and how to reduce cost.

## Matching and scoring

| File | Purpose |
|------|---------|
| [`match_criteria.json`](match_criteria.json) | Crawl title include/exclude, role gate, rules score caps, adjacent skills, tone thresholds, `scoring_rubric_version` |
| [`candidate_profile.md`](candidate_profile.md) | Narrative profile for DeepSeek (strong/weak stack, role targets, scoring instructions) |

Env: `MATCH_DEEPSEEK_SCORE=0` disables the second DeepSeek rubric pass. See `GET /api/match-config` when the app is running.

## Job discovery (crawl)

| File | Purpose |
|------|---------|
| [`crawl_sources.json`](crawl_sources.json) | Enabled boards, ATS slugs, generic HTML boards, `link_include` / `link_exclude` |
| [`crawl_urls.json`](crawl_urls.json) | Quick overrides for portal URLs without editing `crawl_sources.json` |

## Resume content

| File | Purpose |
|------|---------|
| [`experience.json`](experience.json) | Tagged experience bullets for keyword matching when generating variants |
| [`profile.md`](profile.md) | Positioning notes (reference for you and the UI) |
| [`cover-letter-notes.md`](cover-letter-notes.md) | Reusable cover-letter bullets (planned generation) |
| [`resume_feedback_notes.md`](resume_feedback_notes.md) | Global resume feedback notes |

Base LaTeX resume: [`../base/resume.tex`](../base/resume.tex) (not in this folder).

## Per-job feedback (app-generated, editable)

| Directory | Purpose |
|-----------|---------|
| [`job_context/`](job_context/) | One JSON per job slug after you apply feedback — safe to edit in the **Context** tab |

## LLM prompts

| Directory | Purpose |
|-----------|---------|
| [`prompts/`](prompts/) | System/user templates for fetch, analyze, score_match, feedback, etc. |

Edit in the **Prompts** tab or on disk. See [`prompts/README.md`](prompts/README.md).

## Not in this folder

- **`.env`** — API keys and runtime flags (repo root)
- **`applications/`**, **`cover-letter/`** — application tracking and PDFs
- **`data/app.db`** — discovered jobs and applications (SQLite)




