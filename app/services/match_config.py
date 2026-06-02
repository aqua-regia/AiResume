"""Load centralized job-targeting rules from config/match_criteria.json."""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.user_config import MATCH_CRITERIA_PATH, USER_INPUT_DIR

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = MATCH_CRITERIA_PATH

_CACHE: dict[str, Any] | None = None
_CACHE_MTIME: float | None = None


def _read_config() -> dict[str, Any]:
    global _CACHE, _CACHE_MTIME
    if not CONFIG_PATH.exists():
        return {}
    mtime = CONFIG_PATH.stat().st_mtime
    if _CACHE is not None and _CACHE_MTIME == mtime:
        return _CACHE
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    _CACHE = data if isinstance(data, dict) else {}
    _CACHE_MTIME = mtime
    _cached_regex.cache_clear()
    return _CACHE


def reload_match_config() -> dict[str, Any]:
    global _CACHE, _CACHE_MTIME
    _CACHE = None
    _CACHE_MTIME = None
    return _read_config()


def config_path() -> Path:
    return CONFIG_PATH


def section(name: str) -> dict[str, Any]:
    raw = _read_config().get(name, {})
    return raw if isinstance(raw, dict) else {}


def crawl_section() -> dict[str, Any]:
    return section("crawl")


def role_gate_section() -> dict[str, Any]:
    return section("role_gate")


def analyze_caps_section() -> dict[str, Any]:
    return section("analyze_score_caps")


def candidate_profile_path() -> Path:
    from app.services.user_config import candidate_profile_path as _default_profile

    rel = str(_read_config().get("candidate_profile_file") or "candidate_profile.md").strip()
    if rel.startswith("context/"):
        rel = rel.replace("context/", "", 1)
    path = Path(rel)
    if path.is_absolute():
        return path
    primary = USER_INPUT_DIR / path
    if primary.exists():
        return primary
    legacy = ROOT / "context" / path.name
    if legacy.exists():
        return legacy
    return _default_profile()


def search_url_keywords() -> tuple[str, ...]:
    items = crawl_section().get("search_url_keywords") or []
    return tuple(str(x).strip() for x in items if str(x).strip())


def max_job_age_days_default() -> int:
    try:
        return max(1, int(crawl_section().get("max_job_age_days", 90)))
    except (TypeError, ValueError):
        return 90


def accept_any_nonempty_title() -> bool:
    return bool(crawl_section().get("accept_any_nonempty_title", True))


def reject_non_target_roles() -> bool:
    return bool(role_gate_section().get("reject_non_target_roles", False))


def _phrase_to_pattern(phrase: str) -> str:
    """Turn a human phrase into a regex fragment (word boundaries added by caller)."""
    p = phrase.strip()
    if not p:
        return ""
    if p.startswith("regex:"):
        return p[6:]
    escaped = re.escape(p)
    escaped = escaped.replace(r"\ ", r"[- ]?")
    escaped = escaped.replace(r"\-", r"[- ]?")
    if p.rstrip(".").endswith("."):
        escaped = escaped.rstrip(r"\.") + r"\.?"
    return escaped


def compile_phrase_regex(phrases: list[str] | tuple[str, ...]) -> re.Pattern[str] | None:
    parts = [_phrase_to_pattern(str(p)) for p in phrases]
    parts = [p for p in parts if p]
    if not parts:
        return None
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.I)


@lru_cache(maxsize=16)
def _cached_regex(key: str, phrases: tuple[str, ...]) -> re.Pattern[str] | None:
    del key
    return compile_phrase_regex(phrases)


def _phrases(key: str, *, subsection: str = "crawl") -> tuple[str, ...]:
    data = section(subsection)
    raw = data.get(key) or []
    if not isinstance(raw, list):
        return ()
    return tuple(str(x).strip() for x in raw if str(x) and str(x).strip())


def title_include_re() -> re.Pattern[str] | None:
    return _cached_regex("title_include", _phrases("title_include"))


def title_exclude_re() -> re.Pattern[str] | None:
    return _cached_regex("title_exclude", _phrases("title_exclude"))


def seniority_include_re() -> re.Pattern[str] | None:
    return _cached_regex("seniority_include", _phrases("seniority_include"))


def pre_llm_backend_signals_re() -> re.Pattern[str] | None:
    return _cached_regex("pre_llm_backend_signals", _phrases("pre_llm_backend_signals"))


def pre_llm_require_backend_signals() -> bool:
    env = os.environ.get("PRE_LLM_REQUIRE_BACKEND_SIGNALS", "").strip().lower()
    if env in ("0", "false", "no", "off"):
        return False
    if env in ("1", "true", "yes", "on"):
        return True
    return bool(crawl_section().get("pre_llm_require_backend_signals", True))


def pre_llm_signals_min_text_chars() -> int:
    env = os.environ.get("PRE_LLM_SIGNALS_MIN_TEXT_CHARS", "").strip()
    if env.isdigit():
        return max(0, int(env))
    try:
        return max(0, int(crawl_section().get("pre_llm_signals_min_text_chars", 400)))
    except (TypeError, ValueError):
        return 400


def pre_llm_backend_signals_phrases() -> tuple[str, ...]:
    return _phrases("pre_llm_backend_signals")


def pre_llm_backend_signals_min_matches() -> int:
    env = os.environ.get("PRE_LLM_BACKEND_SIGNALS_MIN_MATCHES", "").strip()
    if env.isdigit():
        return max(1, int(env))
    try:
        return max(1, int(crawl_section().get("pre_llm_backend_signals_min_matches", 1)))
    except (TypeError, ValueError):
        return 2


def role_gate_re(key: str) -> re.Pattern[str] | None:
    return _cached_regex(f"role_gate_{key}", _phrases(key, subsection="role_gate"))


def min_years_for_seniority_fallback() -> int:
    try:
        return max(0, int(crawl_section().get("min_years_for_seniority_fallback", 6)))
    except (TypeError, ValueError):
        return 6


def analyze_phrase_list(key: str) -> tuple[str, ...]:
    caps = analyze_caps_section()
    raw = caps.get(key) or []
    if not isinstance(raw, list):
        return ()
    return tuple(str(x).strip().lower() for x in raw if str(x).strip())


def analyze_int(key: str, default: int) -> int:
    try:
        return int(analyze_caps_section().get(key, default))
    except (TypeError, ValueError):
        return default


def adjacent_skills_map() -> dict[str, tuple[str, ...]]:
    raw = analyze_caps_section().get("adjacent_skills") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for required, alts in raw.items():
        if not isinstance(alts, list):
            continue
        out[str(required).lower()] = tuple(str(a).lower() for a in alts if str(a).strip())
    return out


def crawl_title_passes(title: str, context: str = "") -> bool:
    """Return whether a crawled listing title (and optional nearby text) should be kept."""
    if accept_any_nonempty_title():
        return bool((title or "").strip())

    text = f"{title or ''} {context or ''}".strip()
    if not text:
        return False

    title_part = (title or "").strip()
    include = title_include_re()
    if include and title_part and include.search(title_part):
        return True

    if include and include.search(text):
        return True

    seniority = seniority_include_re()
    if seniority and seniority.search(text):
        return True

    years_re = re.compile(
        r"\b(\d+)\+?\s*(?:-\s*(\d+)\+?)?\s*years?\b|\b(\d+)\+\s*yrs?\b",
        re.I,
    )
    min_years = min_years_for_seniority_fallback()
    for m in years_re.finditer(text):
        vals = [int(x) for x in m.groups() if x and str(x).isdigit()]
        if vals and max(vals) >= min_years:
            return True
    return False


def export_config_summary() -> dict[str, Any]:
    """Lightweight snapshot for API/debug — lists and flags only."""
    cfg = _read_config()
    crawl = crawl_section()
    gate = role_gate_section()
    caps = analyze_caps_section()
    return {
        "config_path": str(CONFIG_PATH.relative_to(ROOT)),
        "candidate_profile_file": str(
            cfg.get("candidate_profile_file") or "config/candidate_profile.md"
        ),
        "user_input_dir": str(USER_INPUT_DIR.relative_to(ROOT)),
        "crawl": {
            "accept_any_nonempty_title": accept_any_nonempty_title(),
            "max_job_age_days": max_job_age_days_default(),
            "search_url_keywords": list(search_url_keywords()),
            "title_include_count": len(_phrases("title_include")),
            "title_exclude_count": len(_phrases("title_exclude")),
            "pre_llm_require_backend_signals": pre_llm_require_backend_signals(),
            "pre_llm_backend_signals_count": len(_phrases("pre_llm_backend_signals")),
            "pre_llm_backend_signals_min_matches": pre_llm_backend_signals_min_matches(),
            "pre_llm_signals_min_text_chars": pre_llm_signals_min_text_chars(),
        },
        "role_gate": {
            "reject_non_target_roles": reject_non_target_roles(),
            "min_target_years": gate.get("min_target_years"),
            "max_target_years": gate.get("max_target_years"),
        },
        "analyze_score_caps": {
            "scoring_rubric_version": caps.get("scoring_rubric_version"),
            "dual_scoring": "rules + deepseek (see MATCH_DEEPSEEK_SCORE)",
            "language_gap_markers": list(analyze_phrase_list("language_gap_markers")),
            "max_score_one_language_gap": analyze_int("max_score_one_language_gap", 42),
            "max_score_two_language_gaps": analyze_int("max_score_two_language_gaps", 28),
        },
        "title_include": list(_phrases("title_include")),
        "title_exclude": list(_phrases("title_exclude")),
    }
