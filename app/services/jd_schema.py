"""Fixed job profile JSON schema — extract, normalize, compose JD text."""

from __future__ import annotations

import copy
import re
from typing import Any

EMPTY_JOB_PROFILE: dict[str, Any] = {
    "company": "",
    "job_title": "",
    "location": "",
    "remote_type": "",
    "employment_type": "",
    "seniority": "",
    "years_experience_required": {"min": None, "preferred": None},
    "must_have_skills": [],
    "nice_to_have_skills": [],
    "languages": [],
    "frameworks": [],
    "databases": [],
    "cloud": [],
    "infra_devops": [],
    "messaging_streaming": [],
    "observability": [],
    "testing": [],
    "security": [],
    "architectural_patterns": [],
    "domain_expertise": [],
    "responsibilities_specific": [],
    "scale_signals": [],
    "leadership_signals": [],
    "education_requirements": [],
    "visa_sponsorship": None,
    "keywords_for_resume": [],
    "keywords_for_ats": [],
    "compensation": {"currency": None, "min": None, "max": None},
    "hard_requirements": [],
    "preferred_qualifications": [],
    "low_confidence_observations": [],
    "hiring_priorities": [],
    "engineering_specialization": "",
    "domain_category": "",
    "operational_maturity_signals": [],
    "resume_tailoring_recommendations": [],
    "confidence_notes": [],
}


def _str_list(val: Any, limit: int = 24) -> list[str]:
    if not val:
        return []
    if isinstance(val, str):
        val = [val]
    out: list[str] = []
    for x in val:
        if x is None:
            continue
        s = str(x).strip()
        if s and s not in out:
            out.append(s[:200])
        if len(out) >= limit:
            break
    return out


def _short_words(text: str, max_words: int = 10) -> str:
    text = re.sub(r"\s+", " ", str(text).strip())
    if not text:
        return ""
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]) + "…"


def _short_list(
    val: Any, *, limit: int = 6, max_words: int = 10
) -> list[str]:
    items = _str_list(val, limit=limit * 2)
    out: list[str] = []
    for s in items:
        short = _short_words(s, max_words)
        if short and short not in out:
            out.append(short)
        if len(out) >= limit:
            break
    return out


def _split_resume_ats_keywords(
    resume_kw: list[str], ats_kw: list[str]
) -> tuple[list[str], list[str]]:
    """Resume = short skill tags; ATS = parser tokens not duplicated as phrases."""
    resume: list[str] = []
    seen: set[str] = set()
    for k in resume_kw:
        short = _short_words(k, 4)
        low = short.lower()
        if low and low not in seen:
            seen.add(low)
            resume.append(short)
    resume = resume[:10]
    ats_norm = {k.lower().strip() for k in ats_kw if k}
    for r in seen:
        ats_norm -= {a for a in ats_norm if r in a or a in r}
    ats = sorted(ats_norm)[:16]
    return resume, ats


def _years_block(raw: Any) -> dict[str, int | None]:
    base = {"min": None, "preferred": None}
    if isinstance(raw, dict):
        for k in ("min", "preferred"):
            v = raw.get(k)
            if v is not None and str(v).strip():
                try:
                    base[k] = int(v)
                except (TypeError, ValueError):
                    pass
        return base
    if isinstance(raw, str) and raw.strip():
        import re

        m = re.search(r"(\d+)\+", raw)
        if m:
            base["min"] = int(m.group(1))
        m2 = re.search(r"(\d+)\s*[-–]\s*(\d+)", raw)
        if m2:
            base["min"] = int(m2.group(1))
            base["preferred"] = int(m2.group(2))
    return base


def _compensation(raw: Any) -> dict[str, Any]:
    base = {"currency": None, "min": None, "max": None}
    if not isinstance(raw, dict):
        return base
    c = raw.get("currency")
    if c:
        base["currency"] = str(c)[:8]
    for k in ("min", "max"):
        v = raw.get(k)
        if v is not None:
            try:
                base[k] = int(float(v))
            except (TypeError, ValueError):
                pass
    return base


def normalize_job_profile(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Map LLM / legacy extract output into fixed schema."""
    raw = raw or {}
    p = copy.deepcopy(EMPTY_JOB_PROFILE)

    p["company"] = str(raw.get("company", "")).strip()[:120]
    p["job_title"] = str(
        raw.get("job_title") or raw.get("role_title", "")
    ).strip()[:160]
    p["location"] = str(raw.get("location", "")).strip()[:160]
    p["remote_type"] = str(
        raw.get("remote_type") or raw.get("remote_policy", "")
    ).strip()[:120]
    p["employment_type"] = str(raw.get("employment_type", "")).strip()[:80]
    p["seniority"] = str(raw.get("seniority", "")).strip()[:80]
    if not p["seniority"] and raw.get("role_type"):
        p["seniority"] = str(raw.get("role_type", ""))[:80]

    p["years_experience_required"] = _years_block(
        raw.get("years_experience_required") or raw.get("years_experience")
    )

    p["must_have_skills"] = _short_list(
        raw.get("must_have_skills") or raw.get("hard_requirements"),
        limit=8,
        max_words=6,
    )
    p["nice_to_have_skills"] = _short_list(
        raw.get("nice_to_have_skills")
        or raw.get("preferred_qualifications")
        or raw.get("nice_to_have"),
        limit=6,
        max_words=6,
    )
    p["hard_requirements"] = list(p["must_have_skills"])
    p["preferred_qualifications"] = list(p["nice_to_have_skills"])
    p["low_confidence_observations"] = _short_list(
        raw.get("low_confidence_observations"), limit=4, max_words=12
    )
    p["hiring_priorities"] = _short_list(
        raw.get("hiring_priorities"), limit=5, max_words=8
    )
    p["operational_maturity_signals"] = _short_list(
        raw.get("operational_maturity_signals"), limit=4, max_words=10
    )
    # Fetch/extract only describes the job — tailoring comes from Analyze JD.
    p["resume_tailoring_recommendations"] = []
    p["engineering_specialization"] = str(
        raw.get("engineering_specialization", "")
    ).strip()[:160]
    p["domain_category"] = str(raw.get("domain_category", "")).strip()[:120]

    p["languages"] = _str_list(
        raw.get("languages") or _pick_tools(raw, "language")
    )
    p["frameworks"] = _str_list(raw.get("frameworks"))
    p["databases"] = _str_list(
        raw.get("databases") or _pick_tools(raw, "database")
    )
    p["cloud"] = _str_list(raw.get("cloud") or _pick_tools(raw, "cloud"))
    p["infra_devops"] = _str_list(
        raw.get("infra_devops") or raw.get("databases_infra")
    )
    p["messaging_streaming"] = _str_list(raw.get("messaging_streaming"))
    p["observability"] = _str_list(raw.get("observability"))
    p["testing"] = _str_list(raw.get("testing"))
    p["security"] = _str_list(raw.get("security"))

    if not p["languages"] and raw.get("languages_tools"):
        p["languages"] = _str_list(raw.get("languages_tools"))
    if not p["languages"] and raw.get("tech_stack"):
        p["languages"] = _str_list(raw.get("tech_stack"))

    p["architectural_patterns"] = _str_list(raw.get("architectural_patterns"))
    p["domain_expertise"] = _str_list(
        raw.get("domain_expertise") or raw.get("industry_domain")
    )
    p["responsibilities_specific"] = _short_list(
        raw.get("responsibilities_specific") or raw.get("functional_requirements"),
        limit=5,
        max_words=12,
    )
    p["scale_signals"] = _short_list(
        raw.get("scale_signals") or raw.get("non_functional_requirements"),
        limit=4,
        max_words=10,
    )
    p["leadership_signals"] = _short_list(
        raw.get("leadership_signals") or raw.get("mentorship_requirements"),
        limit=3,
        max_words=10,
    )
    p["education_requirements"] = _str_list(raw.get("education_requirements"))

    visa = raw.get("visa_sponsorship")
    if visa is not None and str(visa).strip():
        p["visa_sponsorship"] = str(visa).strip()[:300]
    elif raw.get("relocation_or_visa"):
        p["visa_sponsorship"] = str(raw.get("relocation_or_visa")).strip()[:300]

    p["keywords_for_resume"], p["keywords_for_ats"] = _split_resume_ats_keywords(
        _str_list(raw.get("keywords_for_resume") or raw.get("matched_keywords_for_resume")),
        _str_list(raw.get("keywords_for_ats")),
    )

    p["compensation"] = _compensation(raw.get("compensation"))

    # Drop LLM meta-commentary ("not stated", "inferred from", etc.)
    p["confidence_notes"] = []

    return p


def _pick_tools(raw: dict[str, Any], kind: str) -> list[str]:
    """Best-effort split from legacy languages_tools strings."""
    items = _str_list(raw.get("languages_tools") or raw.get("tech_stack"))
    if kind == "database":
        keys = ("postgres", "mysql", "mongo", "redis", "dynamo", "cassandra", "sql")
        return [i for i in items if any(k in i.lower() for k in keys)]
    if kind == "cloud":
        keys = ("aws", "gcp", "azure", "cloud")
        return [i for i in items if any(k in i.lower() for k in keys)]
    return items


def job_profile_to_jd_text(p: dict[str, Any]) -> str:
    """Plain text for analyze / storage from structured profile."""
    lines: list[str] = []
    if p.get("company"):
        lines.append(f"Company: {p['company']}")
    if p.get("job_title"):
        lines.append(f"Role: {p['job_title']}")
    yrs = p.get("years_experience_required") or {}
    if yrs.get("min") is not None:
        lines.append(f"Years: {yrs['min']}+")
    if p.get("location"):
        lines.append(f"Location: {p['location']}")
    if p.get("remote_type"):
        lines.append(f"Remote: {p['remote_type']}")
    if p.get("visa_sponsorship"):
        lines.append(f"Visa/relocation: {p['visa_sponsorship']}")

    def block(title: str, items: list[str]) -> None:
        if items:
            lines.append(f"\n## {title}")
            lines.extend(f"- {x}" for x in items)

    block("Must have", p.get("must_have_skills", []))
    block("Preferred", p.get("nice_to_have_skills", []))
    if p.get("engineering_specialization"):
        lines.append(f"\n## Specialization\n- {p['engineering_specialization']}")
    if p.get("domain_category"):
        lines.append(f"\n## Domain category\n- {p['domain_category']}")
    block("Hiring priorities", p.get("hiring_priorities", []))
    block("Operational maturity", p.get("operational_maturity_signals", []))
    block("Resume tailoring", p.get("resume_tailoring_recommendations", []))
    block("Low confidence", p.get("low_confidence_observations", []))
    block("Languages", p.get("languages", []))
    block("Frameworks", p.get("frameworks", []))
    block("Databases", p.get("databases", []))
    block("Cloud", p.get("cloud", []))
    block("Infra / DevOps", p.get("infra_devops", []))
    block("Messaging", p.get("messaging_streaming", []))
    block("Domain", p.get("domain_expertise", []))
    block("Responsibilities", p.get("responsibilities_specific", []))
    block("Scale", p.get("scale_signals", []))
    block("Leadership", p.get("leadership_signals", []))
    block("Keywords", p.get("keywords_for_resume", []))

    return "\n".join(lines).strip()
