"""JD analysis — DeepSeek only (no local rules)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.services.ai_service import ai_unavailable_message, get_ai_service
from app.services.candidate_profile import load_candidate_profile
from app.services.match_config import (
    adjacent_skills_map,
    analyze_int,
    analyze_phrase_list,
)

ROOT = Path(__file__).resolve().parents[2]
_resume_cache: tuple[str, float] | None = None  # (text, mtime)


def load_resume_text() -> str:
    global _resume_cache
    for path in (ROOT / "base" / "resume.tex", ROOT / "latex_resume" / "resume.tex"):
        if path.exists():
            mtime = path.stat().st_mtime
            if _resume_cache and _resume_cache[1] == mtime:
                return _resume_cache[0]
            text = path.read_text(encoding="utf-8")
            _resume_cache = (text, mtime)
            return text
    raise FileNotFoundError(
        "Resume not found. Add base/resume.tex or run compile-resume.sh resume."
    )


def analyze_jd(
    jd: str,
    company: str = "",
    role: str = "",
    slug: str | None = None,
    *,
    usage_meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Analyze JD vs resume using DeepSeek (or OpenAI fallback). No local scoring."""
    del slug  # reserved; analysis is resume-wide, not per-job overrides

    jd = jd.strip()
    if len(jd) < 20:
        raise ValueError("Job description is too short to analyze.")

    ai = get_ai_service()
    if not ai.available:
        raise ValueError(ai_unavailable_message())

    resume_text = load_resume_text()
    llm = ai.analyze_jd_with_resume(
        jd,
        company.strip(),
        role.strip(),
        resume_text,
        usage_meta=usage_meta,
    )
    out = map_llm_to_ui(llm, company.strip(), role.strip(), ai.provider, jd=jd)
    from app.services.match_scorer import attach_dual_scores

    return attach_dual_scores(
        out,
        jd=jd,
        company=company.strip(),
        role=role.strip(),
        resume_text=resume_text,
        llm=llm,
        usage_meta=usage_meta,
    )


def _score_from_stack(stack: list[dict[str, Any]]) -> int:
    if not stack:
        return 0
    have = sum(1 for r in stack if r.get("status") == "have")
    partial = sum(1 for r in stack if r.get("status") == "partial")
    gap = sum(1 for r in stack if r.get("status") == "gap")
    total = have + partial + gap
    if not total:
        return 0
    return int(round((have * 100 + partial * 55) / total))


def _lang_gap_markers() -> tuple[str, ...]:
    return analyze_phrase_list("language_gap_markers")


def _is_language_gap_name(name: str) -> bool:
    n = name.lower()
    return any(m in n for m in _lang_gap_markers())


def _text_has_language_gap(text: str) -> bool:
    t = text.lower()
    if not any(m in t for m in _lang_gap_markers()):
        return False
    neg = (
        "no ",
        "not ",
        "lack",
        "missing",
        "without",
        "gap",
        "mismatch",
        "absent",
        "none",
        "zero",
    )
    return any(n in t for n in neg) or "experience" in t


def _text_has_location_gap(text: str) -> bool:
    t = text.lower()
    return any(h in t for h in analyze_phrase_list("location_gap_hints"))


def _count_language_gaps(llm: dict[str, Any]) -> int:
    seen: set[str] = set()

    def mark(term: str) -> None:
        seen.add(term)

    for row in llm.get("stack") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("status", "")).lower() != "gap":
            continue
        name = str(row.get("name", "")).strip()
        if name and _is_language_gap_name(name):
            mark(name.lower())

    for blob in (
        *(str(x) for x in llm.get("gaps", []) if x),
        *(str(x) for x in llm.get("score_drivers_down", []) if x),
        *(str(x) for x in llm.get("apply_blockers", []) if x),
    ):
        low = blob.lower()
        for m in _lang_gap_markers():
            if m in low and (_text_has_language_gap(blob) or "no " in low or "lack" in low):
                mark(m)

    for sec in llm.get("sections", []):
        if not isinstance(sec, dict):
            continue
        if str(sec.get("id", "")).lower() not in ("gaps", "logistics"):
            continue
        for b in sec.get("bullets", []):
            if _text_has_language_gap(str(b)):
                for m in _lang_gap_markers():
                    if m in str(b).lower():
                        mark(m)

    return len(seen)


def _has_location_mismatch(llm: dict[str, Any]) -> bool:
    for blob in (
        *(str(x) for x in llm.get("gaps", []) if x),
        *(str(x) for x in llm.get("score_drivers_down", []) if x),
        *(str(x) for x in llm.get("apply_blockers", []) if x),
    ):
        if _text_has_location_gap(blob):
            return True
    for sec in llm.get("sections", []):
        if not isinstance(sec, dict):
            continue
        if str(sec.get("id", "")).lower() != "logistics":
            continue
        for b in sec.get("bullets", []):
            if _text_has_location_gap(str(b)):
                return True
    return False


def _count_stack_gaps(stack: list[dict[str, Any]]) -> tuple[int, int]:
    """Returns (language_gaps, other_gaps) from stack rows."""
    lang = other = 0
    for row in stack:
        if str(row.get("status", "")).lower() != "gap":
            continue
        name = str(row.get("name", ""))
        if _is_language_gap_name(name):
            lang += 1
        else:
            other += 1
    return lang, other


def _candidate_skill_text() -> str:
    parts: list[str] = []
    try:
        parts.append(load_resume_text())
    except Exception:
        pass
    try:
        parts.append(load_candidate_profile())
    except Exception:
        pass
    return "\n".join(parts).lower()


def _norm_skill(name: str) -> str:
    return re.sub(r"[^a-z0-9+#.]+", " ", name.lower()).strip()


def _candidate_has(term: str, candidate_text: str) -> bool:
    return bool(term) and term.lower() in candidate_text


def _adjacent_candidate_skill(skill_name: str, candidate_text: str) -> str:
    norm = _norm_skill(skill_name)
    for required, alternatives in adjacent_skills_map().items():
        if required not in norm and norm not in required:
            continue
        for alt in alternatives:
            if _candidate_has(alt, candidate_text):
                return alt
    return ""


def _apply_adjacent_skill_matches(
    stack: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    candidate_text = _candidate_skill_text()
    if not candidate_text:
        return stack, []

    adjusted: list[dict[str, Any]] = []
    notes: list[str] = []
    for row in stack:
        item = dict(row)
        name = str(item.get("name", ""))
        if (
            str(item.get("status", "")).lower() == "gap"
            and name
            and not _is_language_gap_name(name)
        ):
            adjacent = _adjacent_candidate_skill(name, candidate_text)
            if adjacent:
                item["status"] = "partial"
                item["note"] = f"Adjacent experience: {adjacent}"
                notes.append(f"{name} has adjacent resume evidence via {adjacent}")
        adjusted.append(item)
    return adjusted, notes[:6]


def _skill_match_metrics(stack: list[dict[str, Any]]) -> dict[str, int]:
    total = len(stack)
    have = sum(1 for r in stack if r.get("status") == "have")
    partial = sum(1 for r in stack if r.get("status") == "partial")
    gaps = sum(1 for r in stack if r.get("status") == "gap")
    if not total:
        return {
            "required_skill_count": 0,
            "direct_skill_matches": 0,
            "partial_skill_matches": 0,
            "skill_gaps": 0,
            "direct_skill_match_percentage": 0,
            "skill_match_percentage": 0,
        }
    return {
        "required_skill_count": total,
        "direct_skill_matches": have,
        "partial_skill_matches": partial,
        "skill_gaps": gaps,
        "direct_skill_match_percentage": int(round((have * 100) / total)),
        "skill_match_percentage": int(round(((have + partial * 0.4) * 100) / total)),
    }


def _score_from_stack_strict(stack: list[dict[str, Any]]) -> int:
    if not stack:
        return 0
    lang_gaps, other_gaps = _count_stack_gaps(stack)
    have = sum(1 for r in stack if r.get("status") == "have")
    partial = sum(1 for r in stack if r.get("status") == "partial")
    total = have + partial + lang_gaps + other_gaps
    if not total:
        return 0
    raw = (have * 100 + partial * 35) / total
    if lang_gaps >= 2:
        return min(int(round(raw)), 30)
    if lang_gaps == 1:
        return min(int(round(raw)), 42)
    if other_gaps >= 3:
        return min(int(round(raw)), 45)
    if other_gaps >= 2:
        return min(int(round(raw)), 52)
    return int(round(raw))


def _devops_without_backend_feature(llm: dict[str, Any], role: str, jd: str) -> bool:
    text = " ".join(
        str(x).lower()
        for x in (
            role,
            jd[:4000],
            llm.get("role_type", ""),
            llm.get("match_label", ""),
            llm.get("apply_summary", ""),
            *(llm.get("have", []) or []),
            *(llm.get("gaps", []) or []),
            *(llm.get("score_drivers_down", []) or []),
        )
        if x
    )
    devops_hits = sum(1 for h in analyze_phrase_list("devops_only_hints") if h in text)
    backend_hits = sum(1 for h in analyze_phrase_list("backend_feature_hints") if h in text)
    title = role.lower()
    title_is_ops = any(h in title for h in ("devops", "infraops", "infra ops", "sre"))
    return (title_is_ops or devops_hits >= 3) and backend_hits == 0


def _title_based_score_cap(role: str, jd: str) -> int | None:
    title = role.lower()
    body = jd[:2500].lower()
    is_ops_title = any(h in title for h in analyze_phrase_list("devops_title_hints"))
    is_backend_title = any(h in title for h in analyze_phrase_list("backend_title_hints"))
    is_early_career = any(h in title for h in analyze_phrase_list("early_career_title_hints"))
    has_backend_feature_work = any(h in body for h in analyze_phrase_list("backend_feature_hints"))

    if is_early_career and is_ops_title:
        return analyze_int("max_score_early_career_ops_title", 30)
    if is_early_career:
        return analyze_int("max_score_early_career", 38)
    if is_ops_title and not is_backend_title:
        if has_backend_feature_work:
            return analyze_int("max_score_ops_title_with_backend_features", 45)
        return analyze_int("max_score_ops_title_no_backend", 35)
    return None


def _apply_match_score_caps(
    llm: dict[str, Any], llm_score: int, *, role: str = "", jd: str = ""
) -> int:
    """Lower inflated LLM scores when gaps show language/tool/location mismatch."""
    score = max(0, min(100, int(llm_score or 0)))
    stack = [
        r
        for r in (llm.get("stack") or [])
        if isinstance(r, dict) and str(r.get("name", "")).strip()
    ]

    if stack:
        stack_score = _score_from_stack_strict(stack)
        if stack_score < score:
            score = stack_score
        else:
            score = min(stack_score, int(round(score * 0.75 + stack_score * 0.25)))

    lang_gaps = _count_language_gaps(llm)
    if lang_gaps >= 2:
        score = min(score, analyze_int("max_score_two_language_gaps", 28))
    elif lang_gaps == 1:
        score = min(score, analyze_int("max_score_one_language_gap", 42))

    hr_gaps = sum(
        1
        for hr in llm.get("hard_requirements", [])
        if isinstance(hr, dict) and str(hr.get("status", "")).lower() == "gap"
    )
    if hr_gaps >= 2:
        score = min(score, analyze_int("max_score_two_hard_requirement_gaps", 38))
    elif hr_gaps == 1:
        score = min(score, analyze_int("max_score_one_hard_requirement_gap", 48))

    if _has_location_mismatch(llm):
        cap = (
            analyze_int("max_score_location_mismatch", 50)
            if lang_gaps == 0
            else analyze_int("max_score_location_and_language_gaps", 28)
        )
        score = min(score, cap)

    gap_text = " ".join(
        str(x).lower()
        for x in (
            *(llm.get("gaps", []) or []),
            *(llm.get("score_drivers_down", []) or []),
        )
        if x
    )
    if any(h in gap_text for h in analyze_phrase_list("frontend_mobile_hints")):
        score = min(score, analyze_int("max_score_frontend_mobile_mismatch", 32))

    if _devops_without_backend_feature(llm, role, jd):
        score = min(score, analyze_int("max_score_devops_without_backend", 35))

    title_cap = _title_based_score_cap(role, jd)
    if title_cap is not None:
        score = min(score, title_cap)

    return max(0, min(100, score))


def _tone_from_score(score: int, llm_tone: str) -> str:
    if score < analyze_int("tone_bad_below", 38):
        return "bad"
    if score < analyze_int("tone_warn_below", 55):
        return "warn"
    if score >= analyze_int("tone_good_from", 72):
        return "good"
    if llm_tone in ("good", "ok", "warn", "bad"):
        return "ok" if score >= 55 else "warn"
    return "ok"


def map_llm_to_ui(
    llm: dict[str, Any], company: str, role: str, provider: str, *, jd: str = ""
) -> dict[str, Any]:
    """Map first-pass LLM analysis to UI; rules + DeepSeek scores attached in analyze_jd."""
    stack = []
    for row in llm.get("stack", []):
        if not isinstance(row, dict):
            continue
        name = str(row.get("name", "")).strip()
        if not name:
            continue
        status = str(row.get("status", "gap")).lower()
        if status not in ("have", "partial", "gap"):
            status = "gap"
        stack.append(
            {
                "name": name,
                "id": str(row.get("id", name.lower().replace(" ", "_")))[:40],
                "status": status,
                "note": str(row.get("note", ""))[:120],
            }
        )
    stack, adjacent_notes = _apply_adjacent_skill_matches(stack)
    llm = {**llm, "stack": stack}
    skill_metrics = _skill_match_metrics(stack)

    hard_notes = []
    for hr in llm.get("hard_requirements", []):
        if isinstance(hr, dict):
            text = str(hr.get("text", "")).strip()
            st = str(hr.get("status", "verify")).lower()
            if text:
                hard_notes.append(
                    {
                        "text": text[:300],
                        "status": st
                        if st in ("meets", "gap", "verify", "partial")
                        else "verify",
                    }
                )
        elif isinstance(hr, str) and hr.strip():
            hard_notes.append({"text": hr.strip()[:300], "status": "verify"})

    sections = []
    for sec in llm.get("sections", []):
        if not isinstance(sec, dict):
            continue
        bullets = [str(b)[:200] for b in sec.get("bullets", []) if b][:6]
        if bullets:
            sections.append(
                {
                    "id": str(sec.get("id", "misc"))[:20],
                    "title": str(sec.get("title", "Details"))[:60],
                    "bullets": bullets,
                }
            )

    keywords = [
        str(k).lower().strip()[:40]
        for k in llm.get("matched_keywords_for_resume", [])
        if k
    ][:20]

    required_stack = []
    for item in llm.get("required_stack", stack):
        if isinstance(item, dict) and item.get("name"):
            required_stack.append(
                {
                    "id": str(item.get("id", item["name"].lower()))[:40],
                    "label": str(item["name"]),
                }
            )
        elif isinstance(item, dict) and item.get("label"):
            required_stack.append(
                {
                    "id": str(item.get("id", item["label"].lower()))[:40],
                    "label": str(item["label"]),
                }
            )

    languages = []
    for lang in llm.get("languages", []):
        if isinstance(lang, dict) and lang.get("name"):
            languages.append(
                {
                    "name": str(lang["name"]),
                    "likely_hard_requirement": bool(
                        lang.get("likely_hard_requirement", True)
                    ),
                }
            )

    from app.services.match_scorer import build_rules_fit

    rules = build_rules_fit(
        llm,
        role=role,
        jd=jd,
        stack=stack,
        skill_metrics=skill_metrics,
        hard_notes=hard_notes,
        adjacent_notes=adjacent_notes,
    )
    score_down = list(rules.get("score_drivers_down") or [])
    if _title_based_score_cap(role, jd) is not None and not any(
        "title" in x.lower() or "devops" in x.lower() or "accelerator" in x.lower()
        for x in score_down
    ):
        score_down.insert(0, "Job title signals DevOps/early-career, not backend feature work")
        score_down = score_down[:6]
    score_up = list(rules.get("score_drivers_up") or [])

    partials = [str(x) for x in llm.get("partial_matches", []) if x][:12]
    for note in adjacent_notes:
        if note not in partials:
            partials.append(note)
    partials = partials[:12]

    fit = {
        "score": rules["score"],
        "label": rules.get("label") or str(llm.get("match_label", "Resume match"))[:120],
        "tone": rules["tone"],
        "rules_score": rules["score"],
        "rules_tone": rules["tone"],
        "rules_label": rules.get("label", ""),
        "stack": stack,
        **skill_metrics,
        "have": [str(x) for x in llm.get("have", []) if x][:12],
        "partial_matches": partials,
        "gaps": [str(x) for x in llm.get("gaps", []) if x][:12],
        "score_drivers_down": score_down,
        "score_drivers_up": score_up,
        "hard_requirements": hard_notes,
        "resume_boosters": [str(x) for x in llm.get("resume_boosters", []) if x][:8],
        "your_strengths_not_in_jd": [
            str(x) for x in llm.get("your_strengths_not_in_jd", []) if x
        ][:8],
        "scoring": {"rules": rules},
    }

    hard_plain = [h["text"] for h in hard_notes]

    can_apply = str(llm.get("can_apply", "maybe")).lower()
    if can_apply not in ("yes", "no", "maybe"):
        can_apply = "maybe"

    role_type = str(llm.get("role_type", "unclear"))[:40]

    return {
        "company": company,
        "role_title": role,
        "fit": fit,
        "is_engineering_role": bool(llm.get("is_engineering_role", True)),
        "role_type": role_type,
        "can_apply": can_apply,
        "apply_summary": str(llm.get("apply_summary", ""))[:200],
        "apply_blockers": [str(x) for x in llm.get("apply_blockers", []) if x][:8],
        "required_stack": required_stack or [
            {"id": r["id"], "label": r["name"]} for r in stack
        ],
        "hard_requirements": hard_plain,
        "sections": sections,
        "matched_keywords_for_resume": keywords,
        "analyzer": provider,
        "aws_mentioned": bool(llm.get("aws_mentioned")),
        "is_crypto_web3": bool(llm.get("is_crypto_web3")),
        "is_founding_engineer_role": bool(llm.get("is_founding_engineer_role")),
        "languages": languages,
        "protobuf_or_grpc": bool(llm.get("protobuf_or_grpc")),
    }
