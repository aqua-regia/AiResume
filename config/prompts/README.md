# LLM prompts (`config/prompts/`)

Edit these files to change what is sent to DeepSeek/OpenAI. Restart the app after saving (or use the **Prompts** tab — saves apply immediately). Index: [`../README.md`](../README.md).

## Files per task

| Task | System | User template | Optional extras |
|------|--------|---------------|-----------------|
| Job fetch | `extract_job.system.txt` | `extract_job.user.txt` | `extract_job.extra.txt` |
| JD vs resume | `analyze_jd.system.txt` | `analyze_jd.user.txt` | `analyze_jd.extra.txt` |
| Feedback | `parse_feedback.system.txt` | `parse_feedback.user.txt` | `parse_feedback.extra.txt` |
| Slug | `refine_slug.system.txt` | `refine_slug.user.txt` | — |
| Match rubric (0–100) | `score_match.system.txt` | `score_match.user.txt` | — |
| Role years (crawl) | `infer_role_years.system.txt` | `infer_role_years.user.txt` | — |

## Placeholders (user templates)

- `{{url}}`, `{{html}}`, `{{html_metadata}}` — job fetch
- `{{company}}`, `{{role}}`, `{{jd}}`, `{{resume}}` — analyze
- `{{feedback}}` — feedback parse
- `{{url}}`, `{{company}}`, `{{role}}`, `{{proposed}}` — slug

## `.extra.txt`

If present (e.g. `extract_job.extra.txt`), its contents are **appended to the system prompt**. Use this for rules you want without editing the main system file.

## Viewing the actual prompt

After **Fetch**, open **Prompts** tab or expand **“LLM prompt used”** under the fetch status. The user message includes truncated HTML; full HTML length is shown in `html_stats`.
