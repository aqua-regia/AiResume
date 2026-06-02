"""Dual match scores: rules-based caps vs deterministic DeepSeek rubric."""

from __future__ import annotations

import json
import os
from typing import Any

from app.services.candidate_profile import load_candidate_profile
from app.services.match_config import (
    adjacent_skills_map,
    analyze_int,
    analyze_phrase_list,
    section,
)

RUBRIC_VERSION_DEFAULT = "1"


def deepseek_scoring_enabled() -> bool:
    if os.environ.get("MATCH_DEEPSEEK_SCORE", "1").strip().lower() in (
        "0",
        "false",
        "no",
    ):
        return False
    from app.services.ai_service import ai_enabled

    return ai_enabled()


def rubric_version() -> str:
    caps = section("analyze_score_caps")
    return str(caps.get("scoring_rubric_version") or RUBRIC_VERSION_DEFAULT)


def build_rules_fit(
    llm: dict[str, Any],
    *,
    role: str,
    jd: str,
    stack: list[dict[str, Any]],
    skill_metrics: dict[str, int],
    hard_notes: list[dict[str, str]],
    adjacent_notes: list[str],
) -> dict[str, Any]:
    """Rules-based score from analyze caps (config/match_criteria.json)."""
    from app.services.jd_analyzer import (
        _apply_match_score_caps,
        _score_from_stack,
        _tone_from_score,
    )

    score = int(llm.get("match_score", 0) or 0)
    if score <= 0 and stack:
        score = _score_from_stack(stack)
    if score <= 0:
        have_n = len([x for x in llm.get("have", []) if x])
        gap_n = len([x for x in llm.get("gaps", []) if x])
        if have_n or gap_n:
            score = int(round(100 * have_n / max(have_n + gap_n, 1)))

    score = _apply_match_score_caps(llm, score, role=role, jd=jd)
    tone = _tone_from_score(score, str(llm.get("match_tone", "ok")))

    score_down = [str(x) for x in llm.get("score_drivers_down", []) if x][:6]
    if not score_down:
        score_down = [str(x) for x in llm.get("gaps", []) if x][:6]
    score_up = [str(x) for x in llm.get("score_drivers_up", []) if x][:6]
    if not score_up:
        score_up = [str(x) for x in llm.get("have", []) if x][:6]

    return {
        "method": "rules",
        "score": max(0, min(100, score)),
        "tone": tone,
        "label": str(llm.get("match_label", "Rules-based match"))[:120],
        "score_drivers_up": score_up,
        "score_drivers_down": score_down,
        "skill_metrics": skill_metrics,
        "hard_requirements": hard_notes,
        "partial_notes": adjacent_notes[:6],
        "rubric_version": "rules_caps_v1",
    }


def _analysis_summary_for_scorer(llm: dict[str, Any]) -> str:
    payload = {
        "match_score_initial": llm.get("match_score"),
        "role_type": llm.get("role_type"),
        "can_apply": llm.get("can_apply"),
        "have": (llm.get("have") or [])[:8],
        "gaps": (llm.get("gaps") or [])[:8],
        "stack": [
            {
                "name": r.get("name"),
                "status": r.get("status"),
                "note": r.get("note", "")[:80],
            }
            for r in (llm.get("stack") or [])
            if isinstance(r, dict)
        ][:16],
        "hard_requirements": llm.get("hard_requirements", [])[:8],
        "languages": llm.get("languages", [])[:8],
    }
    return json.dumps(payload, indent=2)[:6000]


def compute_deepseek_match_score(
    ai: Any,
    *,
    jd: str,
    company: str,
    role: str,
    resume_text: str,
    llm: dict[str, Any],
    usage_meta: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    if not ai.available:
        return None
    try:
        raw = ai.score_match_deterministic(
            jd=jd,
            company=company,
            role=role,
            resume_text=resume_text,
            analysis_summary=_analysis_summary_for_scorer(llm),
            rubric_version=rubric_version(),
            usage_meta=usage_meta,
        )
    except Exception as e:
        return {
            "method": "deepseek",
            "score": None,
            "tone": "ok",
            "label": f"DeepSeek score failed: {e}",
            "error": str(e),
            "rubric_version": rubric_version(),
        }

    score = raw.get("score")
    try:
        score_int = max(0, min(100, int(score)))
    except (TypeError, ValueError):
        score_int = 0

    tone = str(raw.get("tone", "ok")).lower()
    if tone not in ("good", "ok", "warn", "bad"):
        tone = _tone_from_score_config(score_int)

    return {
        "method": "deepseek",
        "score": score_int,
        "tone": tone,
        "label": str(raw.get("match_label", "DeepSeek rubric match"))[:120],
        "score_drivers_up": [str(x) for x in raw.get("score_drivers_up", []) if x][:6],
        "score_drivers_down": [str(x) for x in raw.get("score_drivers_down", []) if x][:6],
        "language_requirement_type": raw.get("language_requirement_type"),
        "language_groups": raw.get("language_groups", [])[:6],
        "scoring_rules_applied": raw.get("scoring_rules_applied", [])[:12],
        "rubric_version": str(raw.get("rubric_version") or rubric_version()),
    }


def _tone_from_score_config(score: int) -> str:
    if score < analyze_int("tone_bad_below", 38):
        return "bad"
    if score < analyze_int("tone_warn_below", 55):
        return "warn"
    if score >= analyze_int("tone_good_from", 72):
        return "good"
    return "ok"


def attach_dual_scores(
    analysis: dict[str, Any],
    *,
    jd: str,
    company: str,
    role: str,
    resume_text: str,
    llm: dict[str, Any],
    usage_meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Add fit.rules_score, fit.deepseek_score, and fit.scoring to analysis."""
    fit = dict(analysis.get("fit") or {})
    rules = fit.get("scoring", {}).get("rules")
    if not rules:
        rules = {
            "method": "rules",
            "score": fit.get("score", 0),
            "tone": fit.get("tone", "ok"),
            "label": fit.get("label", ""),
            "score_drivers_up": fit.get("score_drivers_up", []),
            "score_drivers_down": fit.get("score_drivers_down", []),
            "rubric_version": "rules_caps_v1",
        }

    deepseek: dict[str, Any] | None = None
    if deepseek_scoring_enabled():
        from app.services.ai_service import get_ai_service

        ai = get_ai_service()
        deepseek = compute_deepseek_match_score(
            ai,
            jd=jd,
            company=company,
            role=role,
            resume_text=resume_text,
            llm=llm,
            usage_meta=usage_meta,
        )

    fit["rules_score"] = rules.get("score", fit.get("score", 0))
    fit["rules_tone"] = rules.get("tone", fit.get("tone", "ok"))
    fit["rules_label"] = rules.get("label", fit.get("label", ""))

    if deepseek and deepseek.get("score") is not None:
        fit["deepseek_score"] = deepseek["score"]
        fit["deepseek_tone"] = deepseek.get("tone", "ok")
        fit["deepseek_label"] = deepseek.get("label", "")
    else:
        fit["deepseek_score"] = None
        fit["deepseek_tone"] = None
        fit["deepseek_label"] = deepseek.get("label", "") if deepseek else ""

    # Primary list sort / legacy field = rules score
    fit["score"] = fit["rules_score"]
    fit["tone"] = fit["rules_tone"]
    fit["label"] = fit["rules_label"]

    fit["scoring"] = {
        "rules": rules,
        "deepseek": deepseek,
        "delta": _score_delta(rules.get("score"), deepseek.get("score") if deepseek else None),
    }

    analysis["fit"] = fit
    return analysis


def _score_delta(rules: Any, deepseek: Any) -> int | None:
    try:
        if rules is None or deepseek is None:
            return None
        return int(deepseek) - int(rules)
    except (TypeError, ValueError):
        return None


def adjacent_skills_for_prompt() -> str:
    return json.dumps(adjacent_skills_map(), indent=2)[:4000]
