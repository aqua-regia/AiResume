"""Record and aggregate LLM token usage for the Metrics dashboard."""

from __future__ import annotations

from typing import Any

import os

from app.database import insert_llm_usage, query_llm_metrics, query_llm_usage_summary


def usage_meta(
    *,
    source: str = "",
    job_link_key: str = "",
    company: str = "",
    role_title: str = "",
    job_link: str = "",
) -> dict[str, str]:
    return {
        "source": (source or "").strip(),
        "job_link_key": (job_link_key or "").strip(),
        "company": (company or "").strip()[:120],
        "role_title": (role_title or "").strip()[:160],
        "job_link": (job_link or "").strip()[:500],
    }


def record_from_chat(
    *,
    prompt_set: str,
    provider: str,
    model: str,
    system: str,
    user: str,
    output_text: str = "",
    response: Any = None,
    usage_meta: dict[str, str] | None = None,
    ok: bool = True,
    error: str = "",
) -> None:
    """Persist one LLM call (API usage when present, else char-based estimates)."""
    meta = usage_meta or {}
    input_chars = len(system or "") + len(user or "")
    output_chars = len(output_text or "")

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    if response is not None:
        usage = getattr(response, "usage", None)
        if usage is not None:
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            total_tokens = int(getattr(usage, "total_tokens", 0) or 0)

    if total_tokens <= 0 and (prompt_tokens or completion_tokens):
        total_tokens = prompt_tokens + completion_tokens

    if total_tokens <= 0:
        # Rough estimate when provider omits usage (~4 chars per token)
        prompt_tokens = max(1, input_chars // 4) if input_chars else 0
        completion_tokens = max(0, output_chars // 4) if output_chars else 0
        total_tokens = prompt_tokens + completion_tokens

    insert_llm_usage(
        {
            "prompt_set": prompt_set,
            "provider": provider or "unknown",
            "model": model or "",
            "source": meta.get("source", ""),
            "job_link_key": meta.get("job_link_key", ""),
            "company": meta.get("company", ""),
            "role_title": meta.get("role_title", ""),
            "job_link": meta.get("job_link", ""),
            "input_chars": input_chars,
            "output_chars": output_chars,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "ok": ok,
            "error": (error or "")[:500],
        }
    )


def metrics_dashboard() -> dict[str, Any]:
    from app.database import query_discovered_jobs_by_board

    llm = query_llm_metrics()
    boards = query_discovered_jobs_by_board()
    return {
        **llm,
        "board_totals": boards.get("totals") or {},
        "by_board": boards.get("by_board") or [],
    }


def _price_per_million(key: str, default: str) -> float:
    try:
        return float(os.environ.get(key, default))
    except ValueError:
        return float(default)


def estimate_cost_usd(prompt_tokens: int, completion_tokens: int) -> float:
    """Approximate USD from token counts (override via .env pricing)."""
    in_m = _price_per_million("LLM_PRICE_INPUT_PER_1M", "0.14")
    out_m = _price_per_million("LLM_PRICE_OUTPUT_PER_1M", "0.28")
    return (max(0, prompt_tokens) / 1_000_000 * in_m) + (
        max(0, completion_tokens) / 1_000_000 * out_m
    )


def usage_summary() -> dict[str, Any]:
    """Today + all-time tokens and estimated cost for the UI floater."""
    raw = query_llm_usage_summary()
    all_t = raw.get("all_time") or {}
    today_t = raw.get("today") or {}
    all_prompt = int(all_t.get("prompt_tokens") or 0)
    all_completion = int(all_t.get("completion_tokens") or 0)
    today_prompt = int(today_t.get("prompt_tokens") or 0)
    today_completion = int(today_t.get("completion_tokens") or 0)
    from app.services.app_timezone import timezone_api_payload

    return {
        **timezone_api_payload(),
        "day": raw.get("day", ""),
        "all_time": {
            "calls": int(all_t.get("calls") or 0),
            "prompt_tokens": all_prompt,
            "completion_tokens": all_completion,
            "total_tokens": int(all_t.get("total_tokens") or 0),
            "cost_usd": round(estimate_cost_usd(all_prompt, all_completion), 4),
        },
        "today": {
            "calls": int(today_t.get("calls") or 0),
            "prompt_tokens": today_prompt,
            "completion_tokens": today_completion,
            "total_tokens": int(today_t.get("total_tokens") or 0),
            "cost_usd": round(estimate_cost_usd(today_prompt, today_completion), 4),
        },
        "pricing": {
            "input_per_1m_usd": _price_per_million("LLM_PRICE_INPUT_PER_1M", "0.14"),
            "output_per_1m_usd": _price_per_million("LLM_PRICE_OUTPUT_PER_1M", "0.28"),
            "note": "Estimate only; set LLM_PRICE_INPUT_PER_1M / LLM_PRICE_OUTPUT_PER_1M in .env",
        },
    }
