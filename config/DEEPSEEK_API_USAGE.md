# DeepSeek API usage and token savings

This app bills **input + output tokens** per LLM call (DeepSeek or OpenAI fallback). A **floating card** on every page shows today’s tokens and estimated USD; full charts are in the **Metrics** tab (`GET /api/metrics/usage`, `GET /api/metrics/summary`). Tune pricing with `LLM_PRICE_INPUT_PER_1M` / `LLM_PRICE_OUTPUT_PER_1M` in `.env`.

---

## What costs the most

| Rank | Prompt | Typical size | When it runs |
|------|--------|--------------|--------------|
| 1 | **`extract_job`** | Largest — up to **48k HTML** + metadata/rendered text (~15k–25k+ input tokens) | Apply fetch, Jobs “Fetch details”, crawl when `CRAWL_FAST=0`, auto-discover when JD is thin |
| 2 | **`analyze_jd`** | JD (16k) + resume (20k) + full `candidate_profile.md` | Apply analyze, generate, auto-discover |
| 3 | **`score_match`** | Similar payload again (JD + resume + profile + analysis summary) | After every `analyze_jd` if `MATCH_DEEPSEEK_SCORE=1` (default) |

**Auto-discover** (`DISCOVER_AUTO_ANALYZE=1`) can run all three per job: optional `extract_job` → `analyze_jd` → `score_match`. That is why discover feels expensive even when crawl itself is cheap (`CRAWL_FAST=1`).

---

## Will skipping jobs before the LLM help?

**Yes**, if many queued jobs are not backend/target roles. The app now supports a **pre-LLM title gate** (no tokens spent on `extract_job`, `analyze_jd`, or `score_match` for that job).

### How it works (two checks)

1. **Title leg** — role title must match `crawl.title_include` (or seniority/years fallback). A direct `title_include` match on the **job title** passes immediately (company name / page text cannot block it). `title_exclude` and `web3_non_backend` are **not** used.
2. **Backend signals leg** — when there is enough page/JD text (default ≥400 chars), **at least 1** phrase from `crawl.pre_llm_backend_signals` in title + body, **or** a `title_include` match on the role title counts as that one signal (e.g. “Senior Backend Engineer”, “Senior Software Engineer”). Set `pre_llm_backend_signals_min_matches` in `match_criteria.json` (default **1**).
3. Short snippets from crawl only run the **title leg**; after fetch, the **full gate** (title + signals) runs again before `analyze_jd`.
4. If either leg fails → **no LLM calls**; job saved as `skipped_llm` with `skip_reason` in SQLite (hidden from New / analyze queue).

This avoids spending tokens on generic “Software Engineer” posts with no backend stack mentioned.

### What is *not* gated (you chose to fetch/analyze)

- **Apply tab** URL fetch (`skip_title_gate=True`) — you explicitly pasted a link.
- **Apply → Analyze JD** — intentional action.

### Enable / disable

```bash
PRE_LLM_TITLE_GATE=1                    # master switch (default on)
PRE_LLM_REQUIRE_BACKEND_SIGNALS=1     # title + tech signals (default on)
PRE_LLM_BACKEND_SIGNALS_MIN_MATCHES=1   # distinct tech phrases required (default 1)
PRE_LLM_SIGNALS_MIN_TEXT_CHARS=400      # defer signal check until JD/HTML is this long
PRE_LLM_TITLE_GATE=0                  # disable entire gate
PRE_LLM_REQUIRE_BACKEND_SIGNALS=0     # title_include only, no tech signal requirement
```

Tune signals in `config/match_criteria.json` → `crawl.pre_llm_backend_signals` (add your stack from resume/DB list).

Code: [`app/services/pre_llm_gate.py`](../app/services/pre_llm_gate.py), [`app/services/discovered_skip.py`](../app/services/discovered_skip.py).

### Tuning `title_include`

Edit `config/match_criteria.json` → `crawl.title_include` and `pre_llm_backend_signals`. If the list is too narrow, good jobs may be skipped; too wide, fewer token savings.

**Note:** `accept_any_nonempty_title: true` only relaxes **board link discovery** during crawl; it does **not** disable the pre-LLM gate when `PRE_LLM_TITLE_GATE=1`.

---

## Cut auto-discover cost (biggest lever after the gate)

| Setting | Effect |
|---------|--------|
| `DISCOVER_AUTO_ANALYZE=0` | Stops background `extract_job` + `analyze_jd` + `score_match` entirely |
| `MATCH_DEEPSEEK_SCORE=0` | Removes **`score_match`** (~one full LLM call per analyze) |
| `CRAWL_FAST=1` | Crawl saves listings with HTTP text only — **no `extract_job` at crawl time** |
| `PRE_LLM_TITLE_GATE=1` | Skips LLM when title/page text fails `title_include` (default) |

Recommended cheap setup:

```bash
DISCOVER_AUTO_ANALYZE=0
MATCH_DEEPSEEK_SCORE=0
CRAWL_FAST=1
PRE_LLM_TITLE_GATE=1
```

Analyze only jobs you open in **Apply** or run **Analyze JD** manually.

---

## Per-prompt reference (one call = one prompt set)

Files live under `config/prompts/`. Loader: [`prompt_loader.py`](../app/services/prompt_loader.py).

### `extract_job` — job page → JSON

- **Input:** `{{html}}` up to 48k chars, `{{html_metadata}}` (+ up to 25k rendered browser text).
- **Triggers:** Apply fetch (ungated), discover fetch, crawl slow path, auto-discover when JD &lt; 200 chars or profile thin.
- **Skipped when:** Pre-LLM gate fails on downloaded page text.

### `analyze_jd` — JD vs resume

- **Input:** JD 16k, resume 20k, `candidate_profile.md`.
- **Triggers:** Apply analyze, generate, discover analyze, auto-discover.
- **Skipped when:** Gate fails on listing title + existing `jd_text` before auto-analyze starts.

### `score_match` — second 0–100 score

- **Input:** JD, resume, profile, analysis summary (~6k).
- **Triggers:** End of `analyze_jd` when `MATCH_DEEPSEEK_SCORE=1`.
- **Skip:** `MATCH_DEEPSEEK_SCORE=0` (rules-only score still shown).

### Smaller calls

| Prompt | When |
|--------|------|
| `parse_feedback` | Apply feedback & regenerate |
| `infer_role_years` | Crawl when `CRAWL_AI_YEAR_FILTER=1` |
| `refine_slug` | First slug for a new application |
| `base_resume_rewrite` | Base resume tab |

---

## Auto-discover flow (with gate)

```
discovered job in queue
    │
    ├─ PRE_LLM_TITLE_GATE: title matches title_include?
    │       NO → skipped_llm (0 tokens)
    │       YES ↓
    ├─ enough JD/HTML text? → ≥1 signal (title_include on role title counts)?
    │       NO → skipped_llm (0 tokens)
    │       YES ↓
    ├─ need full page? → download HTML
    │       ├─ gate on page text → skip extract_job (0 tokens)
    │       └─ else extract_job  ← expensive
    ├─ analyze_jd          ← expensive
    └─ score_match?        ← expensive if MATCH_DEEPSEEK_SCORE=1
```

---

## Metrics and skipped jobs

- **Metrics tab:** tokens per prompt type and source (`discover_auto`, `crawl_extract`, `apply_fetch`, …).
- **Skipped jobs:** Jobs tab → **Not analyzed** (bucket `gate_skipped`), or DB `discovered_jobs` where `status = 'skipped_llm'` (`skip_reason` column).
- **Clear DB** also clears `llm_usage` metrics.

---

## Environment quick reference

See [`.env.example`](../.env.example).

| Variable | Default | Token impact |
|----------|---------|--------------|
| `PRE_LLM_TITLE_GATE` | `1` | Skips extract/analyze on non-matching titles (automated paths) |
| `DISCOVER_AUTO_ANALYZE` | `1` | Background analyze queue |
| `MATCH_DEEPSEEK_SCORE` | `1` | Extra LLM per analyze |
| `CRAWL_FAST` | `1` | No extract at crawl |
| `CRAWL_AI_YEAR_FILTER` | `1` | `infer_role_years` during crawl |
| `AI_ENABLED` | `1` | `0` = no LLM at all |

---

## Rough token math

- English prose ≈ **4 characters per token**.
- `extract_job` on a heavy page: **~15k–25k+ input tokens** before output.
- Full analyze + score: often **~8k–20k+ input tokens** each pass, depending on JD/resume/profile size.

Use **Metrics** after a crawl/analyze session to see which prompt types dominated spend.
