"""Build concise JD text from structured fetch fields — no generic leadership fluff."""

from __future__ import annotations

import re
from typing import Any

# Bullets that add no signal for resume tailoring
_VAGUE_MENTOR_RE = re.compile(
    r"^(?:[-*•]\s*)?(?:mentor(?:ing)?\s+peers|sharing knowledge|"
    r"collaborate with (?:product|design|engineering)|"
    r"work with (?:stakeholders|cross[- ]functional))",
    re.I,
)

_GENERIC_JD_RE = re.compile(
    r"^(?:[-*•]\s*)?"
    r"(?:drive technically complex|design and build large-scale distributed systems|"
    r"work across the full stack|collaborate with product|mentor other engineers|"
    r"own features from ideation|fast-paced|team player|self[- ]starter|"
    r"excellent communication|passionate about|world[- ]class|dynamic environment|"
    r"think outside the box|wear many hats|stakeholders?)\b",
    re.I,
)


def _lines(
    items: Any, prefix: str = "- ", *, drop_vague_mentor: bool = False
) -> list[str]:
    if not items:
        return []
    out: list[str] = []
    for x in items:
        if not x:
            continue
        t = str(x).strip()
        if not t or _GENERIC_JD_RE.match(t):
            continue
        if drop_vague_mentor and _VAGUE_MENTOR_RE.match(t):
            continue
        if not t.startswith(("-", "•", "*")):
            t = prefix + t
        out.append(t)
    return out


def _section(title: str, lines: list[str]) -> str:
    if not lines:
        return ""
    return f"## {title}\n" + "\n".join(lines)


def compose_jd_text(extracted: dict[str, Any]) -> str:
    """Structured sections: domain, stack, DB/infra, functional, non-functional, mentorship."""
    sections: list[str] = []

    domain = str(extracted.get("industry_domain", "")).strip()
    if domain:
        sections.append(f"## Domain & industry\n- {domain}")

    langs = _lines(extracted.get("languages_tools") or extracted.get("tech_stack"))
    if langs:
        sections.append(_section("Languages & tools", langs))

    db = _lines(extracted.get("databases_infra"))
    if db:
        sections.append(_section("Databases & infrastructure", db))

    years = str(extracted.get("years_experience", "")).strip()
    func = _lines(extracted.get("functional_requirements"))
    if years and not any(years in f for f in func):
        func.insert(0, f"- {years}")
    if func:
        sections.append(_section("Functional requirements", func))

    nfunc = _lines(extracted.get("non_functional_requirements"))
    if nfunc:
        sections.append(_section("Non-functional requirements", nfunc))

    mentor = _lines(
        extracted.get("mentorship_requirements") or extracted.get("mentorship"),
        drop_vague_mentor=True,
    )
    if mentor:
        sections.append(_section("Mentorship", mentor))

    hard = _lines(extracted.get("hard_requirements"))
    if hard:
        sections.append(_section("Hard requirements", hard))

    nice = _lines(extracted.get("nice_to_have"))
    if nice:
        sections.append(_section("Nice to have", nice))

    loc_parts = []
    for key, label in (
        ("location", "Location"),
        ("remote_policy", "Remote"),
        ("relocation_or_visa", "Relocation / visa"),
        ("employment_type", "Employment"),
    ):
        v = str(extracted.get(key, "")).strip()
        if v and v.lower() not in ("not stated", "n/a", "unknown", ""):
            loc_parts.append(f"- {label}: {v}")
    if loc_parts:
        sections.append("## Logistics\n" + "\n".join(loc_parts))

    if sections:
        return "\n\n".join(sections)

    raw = str(extracted.get("jd_text", "")).strip()
    return _scrub_generic_jd(raw)


def _scrub_generic_jd(text: str) -> str:
    if not text:
        return ""
    kept: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if _GENERIC_JD_RE.match(s):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept).strip()
