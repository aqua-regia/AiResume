"""Experience/seniority gate for crawler indexing."""

from __future__ import annotations

import os
import re
from typing import Any

from app.services.match_config import (
    reject_non_target_roles,
    role_gate_re,
    role_gate_section,
)

YEARS = re.compile(
    r"\b(\d+)\+?\s*(?:-\s*(\d+)\+?)?\s*(?:years?|yrs?)\b|\b(\d+)\+\s*(?:years?|yrs?)\b",
    re.I,
)


def _gate_pat(key: str) -> re.Pattern[str] | None:
    return role_gate_re(key)


def role_years_gate(title: str, company: str, jd_text: str) -> dict[str, Any]:
    """Return keep/reason plus estimated years without rejecting crawler results."""
    text = f"{title}\n{jd_text[:12000]}"
    local = _local_gate(title, text)
    if local["confidence"] == "high":
        return local

    if _use_ai_year_filter():
        try:
            from app.services.ai_service import get_ai_service

            ai = get_ai_service()
            if ai.available:
                from app.services.llm_usage import usage_meta

                inferred = ai.infer_role_years(
                    title,
                    company,
                    jd_text,
                    usage_meta=usage_meta(
                        source="crawl_years",
                        company=company,
                        role_title=title,
                    ),
                )
                return _normalize_ai_gate(inferred)
        except Exception as e:
            local["reason"] = f"{local['reason']} (AI fallback failed: {e})"
    return local


def _local_gate(title: str, text: str) -> dict[str, Any]:
    title_text = title or ""
    min_years, max_years = _extract_years(text)
    if min_years is not None:
        return _out(True, min_years, max_years, "explicit years observed", "high")

    target_seniority = _gate_pat("target_seniority")
    if target_seniority and target_seniority.search(title_text):
        inferred = _seniority_estimate(title_text)
        return _out(True, inferred[0], inferred[1], "seniority title implies target range", "medium")

    signals = []
    low = _gate_pat("low_seniority")
    if low and low.search(text):
        signals.append("entry/junior/accelerator signal")
    excluded = _gate_pat("excluded_role")
    if excluded and excluded.search(title_text):
        signals.append("non-target role family signal")
    target_role = _gate_pat("target_role")
    if title_text and target_role and not target_role.search(title_text):
        signals.append("non-target title")
    if signals:
        if reject_non_target_roles():
            return _out(
                False,
                None,
                None,
                f"rejected: {'; '.join(signals)}",
                "high",
            )
        return _out(True, None, None, f"{'; '.join(signals)}; kept for scoring", "medium")
    return _out(True, None, None, "no explicit years/seniority; kept for scoring", "medium")


def _extract_years(text: str) -> tuple[int | None, int | None]:
    values: list[tuple[int, int | None]] = []
    for m in YEARS.finditer(text):
        nums = [int(x) for x in m.groups() if x and x.isdigit()]
        if not nums:
            continue
        if len(nums) == 1:
            values.append((nums[0], None))
        else:
            values.append((nums[0], nums[1]))
    if not values:
        return None, None
    for lo, hi in values:
        if lo >= 2:
            return lo, hi
    return values[0]


def _seniority_estimate(title: str) -> tuple[int, int]:
    gate = role_gate_section()
    try:
        min_y = int(gate.get("min_target_years", 6))
        max_y = int(gate.get("max_target_years", 13))
    except (TypeError, ValueError):
        min_y, max_y = 6, 13
    t = title.lower()
    if any(x in t for x in ("staff", "principal", "architect", "lead")):
        return max(8, min_y + 2), max_y
    return min_y, min(min_y + 4, max_y)


def _normalize_ai_gate(data: dict[str, Any]) -> dict[str, Any]:
    min_years = _to_int(data.get("min_years"))
    max_years = _to_int(data.get("max_years"))
    return _out(
        True,
        min_years,
        max_years,
        str(data.get("reason") or data.get("estimated_years") or "AI inferred years"),
        "ai",
    )


def _to_int(x: Any) -> int | None:
    try:
        return int(x) if x is not None and str(x).strip() != "" else None
    except (TypeError, ValueError):
        return None


def _use_ai_year_filter() -> bool:
    from app.services.ai_service import ai_enabled

    if not ai_enabled():
        return False
    return os.environ.get("CRAWL_AI_YEAR_FILTER", "1").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _out(
    keep: bool,
    min_years: int | None,
    max_years: int | None,
    reason: str,
    confidence: str,
) -> dict[str, Any]:
    return {
        "keep": keep,
        "min_years": min_years,
        "max_years": max_years,
        "reason": reason,
        "confidence": confidence,
    }
