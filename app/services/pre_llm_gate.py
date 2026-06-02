"""Skip expensive LLM calls when title/tech signals do not match targeting rules."""

from __future__ import annotations

import os
import re

from app.services.match_config import (
    compile_phrase_regex,
    min_years_for_seniority_fallback,
    pre_llm_backend_signals_min_matches,
    pre_llm_backend_signals_phrases,
    pre_llm_require_backend_signals,
    pre_llm_signals_min_text_chars,
    seniority_include_re,
    title_include_re,
)

_YEARS_RE = re.compile(
    r"\b(\d+)\+?\s*(?:-\s*(\d+)\+?)?\s*years?\b|\b(\d+)\+\s*yrs?\b",
    re.I,
)


def pre_llm_title_gate_enabled() -> bool:
    """When on, automated paths skip extract/analyze if gate fails."""
    return os.environ.get("PRE_LLM_TITLE_GATE", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _title_leg_passes(title: str, full_text: str) -> tuple[bool, str]:
    """Role title must match title_include (or seniority fallback on title)."""
    title_part = (title or "").strip()
    if not title_part:
        title_part = (full_text or "").strip()[:500]
    if not title_part and not (full_text or "").strip():
        return False, "empty title and page text"

    include = title_include_re()
    if include and include.search(title_part):
        return True, ""

    seniority = seniority_include_re()
    if seniority and seniority.search(title_part):
        return True, ""

    min_years = min_years_for_seniority_fallback()
    for m in _YEARS_RE.finditer(title_part):
        vals = [int(x) for x in m.groups() if x and str(x).isdigit()]
        if vals and max(vals) >= min_years:
            return True, ""

    return False, "title does not match title_include (or seniority)"


def count_backend_signal_matches(title: str, page_text: str) -> tuple[int, list[str]]:
    """Count distinct pre_llm_backend_signals phrases found in title + body."""
    title_part = (title or "").strip()
    combined = f"{title_part} {page_text or ''}".strip()
    if not combined:
        return 0, []
    matched: list[str] = []
    include = title_include_re()
    if include and title_part and include.search(title_part):
        matched.append("title_include(role)")
    for phrase in pre_llm_backend_signals_phrases():
        if phrase in matched:
            continue
        pat = compile_phrase_regex([phrase])
        if pat and pat.search(combined):
            matched.append(phrase)
    return len(matched), matched


def _backend_signals_passes(title: str, page_text: str) -> tuple[bool, str]:
    """At least N distinct pre_llm_backend_signals phrases in title + body (JD/HTML)."""
    min_matches = pre_llm_backend_signals_min_matches()
    phrases = pre_llm_backend_signals_phrases()
    if not phrases:
        return True, ""

    combined = f"{title or ''} {page_text or ''}".strip()
    if not combined:
        return False, "no text to check for backend tech signals"

    count, matched = count_backend_signal_matches(title, page_text)
    if count >= min_matches:
        return True, ""

    if count == 0:
        return (
            False,
            f"no backend tech signals in title or page (need {min_matches}; "
            "see crawl.pre_llm_backend_signals in match_criteria.json)",
        )
    sample = ", ".join(matched[:4])
    return (
        False,
        f"only {count} backend tech signal(s) ({sample}); need at least {min_matches}",
    )


def pre_llm_gate_passes(
    title: str,
    page_text: str = "",
    *,
    defer_short_text: bool = False,
    require_backend_signals: bool | None = None,
) -> tuple[bool, str]:
    """
    Full pre-LLM gate: title leg + optional backend tech signals in page text.

    defer_short_text: when page_text is shorter than pre_llm_signals_min_text_chars,
    only enforce the title leg (fetch may add JD text with signals).
    """
    ok_title, reason_title = _title_leg_passes(title, page_text)
    if not ok_title:
        return False, reason_title

    if require_backend_signals is None:
        require_backend_signals = pre_llm_require_backend_signals()
    if not require_backend_signals:
        return True, ""

    min_chars = pre_llm_signals_min_text_chars()
    if defer_short_text and len((page_text or "").strip()) < min_chars:
        return True, ""

    return _backend_signals_passes(title, page_text)


def pre_llm_title_passes(
    title: str,
    page_text: str = "",
    *,
    defer_short_text: bool = False,
) -> tuple[bool, str]:
    """Alias for pre_llm_gate_passes (title + backend signals)."""
    return pre_llm_gate_passes(title, page_text, defer_short_text=defer_short_text)


def page_text_for_gate(html: str, rendered_text: str = "", metadata: str = "") -> str:
    from app.services.board_fetchers.common import strip_html

    parts: list[str] = []
    if metadata:
        parts.append(metadata[:8000])
    if rendered_text:
        parts.append(rendered_text[:18000])
    if html:
        parts.append(strip_html(html)[:24000])
    return "\n".join(parts)[:40000]
