"""Compare JD requirements against skills actually on the resume."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
from app.services.user_config import experience_json_path

EXPERIENCE_JSON = experience_json_path()


def _load_job_overrides(slug: str | None) -> tuple[set[str], dict[str, str]]:
    if not slug:
        return set(), {}
    try:
        from app.services.feedback_processor import load_job_context

        ctx = load_job_context(slug)
        adds = {normalize_tag(s) for s in ctx.get("resume_skills_add", [])}
        bridges = {
            normalize_tag(k): normalize_tag(v)
            for k, v in ctx.get("skill_bridges", {}).items()
        }
        return adds, bridges
    except Exception:
        return set(), {}

# Skills you can claim from resume + experience.json (not aspirational)
DEFAULT_RESUME_SKILLS = [
    "python",
    "go",
    "golang",
    "javascript",
    "typescript",
    "sql",
    "solidity",
    "aws",
    "ecs",
    "lambda",
    "step functions",
    "api gateway",
    "dynamodb",
    "postgresql",
    "redis",
    "graphql",
    "grpc",
    "protobuf",
    "terraform",
    "ci/cd",
    "docker",
    "autoscaling",
    "vpc",
    "merkle",
    "founding",
    "mentor",
    "serverless",
]

ALIASES: dict[str, str] = {
    "golang": "go",
    "k8s": "kubernetes",
    "postgres": "postgresql",
    "amazon web services": "aws",
    "node": "javascript",
    "node.js": "javascript",
    "api gateway": "aws",  # strong AWS proxy, not exact match
}


def load_resume_skills(slug: str | None = None) -> set[str]:
    skills = {normalize_tag(s) for s in DEFAULT_RESUME_SKILLS}
    adds, _ = _load_job_overrides(slug)
    skills |= adds
    if EXPERIENCE_JSON.exists():
        data = json.loads(EXPERIENCE_JSON.read_text(encoding="utf-8"))
        for s in data.get("resume_skills", []):
            skills.add(normalize_tag(s))
        for b in data.get("bullets", []):
            for t in b.get("tags", []):
                skills.add(normalize_tag(t))
        # Parse skill strings from resume template
        for key in ("languages_default", "cloud_default", "cloud_heavy", "data_default"):
            text = data.get("skills", {}).get(key, "").lower()
            for token in re.findall(r"[a-z][a-z0-9+./ ]*", text):
                token = token.strip()
                if len(token) > 2:
                    skills.add(normalize_tag(token.split()[0]))
    return skills


def normalize_tag(tag: str) -> str:
    t = tag.lower().strip()
    return ALIASES.get(t, t)


# Must appear on resume explicitly — no "adjacent skill" downgrade
STRICT_ON_RESUME = frozenset({"fastapi", "kubernetes", "argocd"})


def user_has(
    skill_id: str, resume: set[str], bridges: dict[str, str] | None = None
) -> str:
    """Return have | partial | gap."""
    sid = normalize_tag(skill_id)
    bridges = bridges or {}
    if sid in resume:
        return "have"
    if sid in ALIASES and ALIASES.get(sid) in resume:
        return "have"

    if sid in bridges:
        eq = normalize_tag(bridges[sid])
        if eq in resume:
            return "partial"

    if sid in STRICT_ON_RESUME:
        return "gap"

    # Softer partial only for non-critical stack items
    PARTIAL_MAP: dict[str, list[str]] = {
        "terraform": ["aws", "ecs", "ci/cd"],
        "kafka": ["aws", "python"],
    }
    for rel in PARTIAL_MAP.get(sid, []):
        if rel in resume:
            return "partial"
    return "gap"


def compare_fit(
    jd: str,
    required_stack: list[dict[str, str]],
    hard_requirements: list[str],
    slug: str | None = None,
) -> dict[str, Any]:
    resume = load_resume_skills(slug)
    _, bridges = _load_job_overrides(slug)

    stack_rows: list[dict[str, str]] = []
    have_n = 0
    partial_n = 0
    for item in required_stack:
        status = user_has(item["id"], resume, bridges)
        if status == "have":
            have_n += 1
        elif status == "partial":
            partial_n += 1
        note = ""
        if status == "partial" and item["id"] in bridges:
            note = f"via {bridges[item['id']]}"
        stack_rows.append(
            {
                "name": item["label"],
                "id": item["id"],
                "status": status,
                "note": note,
            }
        )

    gaps = [r["name"] for r in stack_rows if r["status"] == "gap"]
    partial = [r["name"] for r in stack_rows if r["status"] == "partial"]
    have = [r["name"] for r in stack_rows if r["status"] == "have"]

    # Score from explicit stack (primary)
    if required_stack:
        score = int(100 * have_n / len(required_stack))
        score += min(25, partial_n * 8)
        score -= len(gaps) * 6
    else:
        score = 50

    # Hard requirements check
    req_notes: list[dict[str, str]] = []
    for req in hard_requirements:
        note = _check_hard_requirement(req, resume)
        req_notes.append({"text": req, "status": note})
        if note == "gap":
            score = max(0, score - 8)
        elif note == "meets":
            score = min(100, score + 3)

    score = max(0, min(100, score))

    if score >= 78:
        label, tone = "Strong fit", "good"
    elif score >= 55:
        label, tone = "Good fit — fix gaps in resume", "ok"
    elif score >= 35:
        label, tone = "Stretch — highlight differences", "warn"
    else:
        label, tone = "Weak fit — stack mismatch", "bad"

    boosters = _resume_boosters(stack_rows, gaps, partial, hard_requirements, req_notes)

    return {
        "score": score,
        "label": label,
        "tone": tone,
        "stack": stack_rows,
        "have": have,
        "partial_matches": partial,
        "gaps": gaps,
        "hard_requirements": req_notes,
        "resume_boosters": boosters,
        "your_strengths_not_in_jd": _extras_not_in_jd(required_stack, resume),
    }


def _check_hard_requirement(req: str, resume: set[str]) -> str:
    r = req.lower()
    if "python" in r and ("year" in r or "experience" in r):
        if "python" in resume:
            return "meets"
        return "gap"
    if "go" in r or "golang" in r:
        if "go" in resume or "golang" in resume:
            return "meets"
        return "gap"
    if "aws" in r:
        return "meets" if "aws" in resume else "gap"
    if "kubernetes" in r or "k8s" in r:
        if "kubernetes" in resume:
            return "meets"
        return "partial" if "ecs" in resume or "docker" in resume else "gap"
    return "verify"


def _resume_boosters(
    stack_rows: list[dict[str, str]],
    gaps: list[str],
    partial: list[str],
    hard_requirements: list[str],
    req_notes: list[dict[str, str]],
) -> list[str]:
    tips: list[str] = []
    for name in gaps:
        if name == "FastAPI":
            tips.append(
                "Gap: FastAPI — add only if true; else stress Python production APIs at CoinSwitch/Kelp scale"
            )
        elif name == "Kubernetes":
            tips.append(
                "Gap: Kubernetes — mention ECS/container ops + any K8s touch; or honest adjacent: Docker, CI deploy pipelines"
            )
        elif name == "ArgoCD":
            tips.append(
                "Gap: ArgoCD — tie to CodePipeline/CI-CD you owned; add GitOps only if applicable"
            )
        else:
            tips.append(f"Gap: {name} — add to Skills if accurate, or one bullet showing equivalent")

    for name in partial:
        tips.append(f"Partial: {name} — one resume line bridging from AWS/ECS/Python")

    for rn in req_notes:
        if rn["status"] == "meets" and "python" in rn["text"].lower():
            tips.append("Hard req: Python years — you exceed; state years explicitly in summary")
        elif rn["status"] == "gap":
            tips.append(f"Hard req risk: {rn['text'][:80]}… — address in cover letter")

    if not tips:
        tips.append("Stack aligns — tailor bullets with JD keywords (Go, Python, AWS, PostgreSQL)")

    return tips[:6]


def _extras_not_in_jd(
    required_stack: list[dict[str, str]], resume: set[str]
) -> list[str]:
    jd_ids = {normalize_tag(x["id"]) for x in required_stack}
    extras = []
    for s in ("defi", "web3", "founding", "merkle", "solidity", "exchange"):
        if s in resume and s not in jd_ids:
            extras.append(s)
    return extras[:5]
