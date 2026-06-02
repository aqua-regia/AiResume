"""Turn user feedback into per-job context + resume overrides."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
from app.services.user_config import job_context_dir

JOB_CONTEXT_DIR = job_context_dir()


def job_context_path(slug: str) -> Path:
    JOB_CONTEXT_DIR.mkdir(parents=True, exist_ok=True)
    return JOB_CONTEXT_DIR / f"{slug}.json"


def load_job_context(slug: str) -> dict[str, Any]:
    path = job_context_path(slug)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "slug": slug,
        "resume_skills_add": [],
        "skill_bridges": {},
        "extra_bullets": {},
        "skills_line_add": [],
        "summary_extra": "",
        "feedback_log": [],
    }


def save_job_context(slug: str, ctx: dict[str, Any]) -> Path:
    path = job_context_path(slug)
    path.write_text(json.dumps(ctx, indent=2), encoding="utf-8")
    return path


def process_feedback(
    slug: str,
    feedback_text: str,
    company: str = "",
    *,
    role: str = "",
    jd_text: str = "",
    resume_text: str = "",
) -> dict[str, Any]:
    """Merge new feedback into job context (rules + optional AI)."""
    ctx = load_job_context(slug)
    ctx["feedback_log"] = ctx.get("feedback_log", [])
    ctx["feedback_log"].append(feedback_text.strip())
    ctx["resume_edit_notes"] = _uniq_list(
        ctx.get("resume_edit_notes", []) + _feedback_lines(feedback_text)
    )

    parsed = _parse_feedback_rules(feedback_text)
    if len(feedback_text) > 40:
        from app.services.ai_service import get_ai_service

        ai = get_ai_service()
        if ai.available:
            from app.services.llm_usage import usage_meta

            ai_parsed = ai.parse_feedback(
                feedback_text,
                company,
                role=role,
                jd_text=jd_text,
                resume_text=resume_text,
                usage_meta=usage_meta(
                    source="apply_feedback",
                    company=company,
                    role_title=role,
                ),
            ) or {}
            parsed = _merge_parsed(parsed, ai_parsed)

    ctx["resume_skills_add"] = _uniq_list(
        ctx.get("resume_skills_add", []) + parsed.get("resume_skills_add", [])
    )
    ctx["skill_bridges"] = {**ctx.get("skill_bridges", {}), **parsed.get("skill_bridges", {})}
    for comp, bullets in parsed.get("extra_bullets", {}).items():
        existing = ctx.setdefault("extra_bullets", {}).get(comp, [])
        ctx["extra_bullets"][comp] = _uniq_list(existing + bullets)
    if parsed.get("summary_extra"):
        ctx["summary_extra"] = parsed["summary_extra"]
    if parsed.get("skills_line_add"):
        ctx["skills_line_add"] = _uniq_list(
            ctx.get("skills_line_add", []) + parsed["skills_line_add"]
        )
    ctx["last_parsed_feedback"] = parsed

    save_job_context(slug, ctx)
    return ctx


def _parse_feedback_rules(text: str) -> dict[str, Any]:
    t = text.lower()
    out: dict[str, Any] = {
        "resume_skills_add": [],
        "skill_bridges": {},
        "extra_bullets": {},
        "skills_line_add": [],
        "summary_extra": "",
    }

    if "flask" in t:
        out["resume_skills_add"].append("flask")
        out["skill_bridges"]["fastapi"] = "flask"

    if "codepipeline" in t or "code pipeline" in t:
        out["resume_skills_add"].extend(["codepipeline", "ci/cd"])
        out["skill_bridges"]["argocd"] = "codepipeline"

    if "ecs" in t or "autoscaling" in t:
        out["resume_skills_add"].extend(["ecs", "autoscaling", "docker"])
        out["skill_bridges"]["kubernetes"] = "ecs"

    if "not expert" in t and "kubernetes" in t and "ecs" in t:
        out["skill_bridges"]["kubernetes"] = "ecs"

    if "python" in t and ("exchange" in t or "wallet" in t):
        out["extra_bullets"].setdefault("CoinSwitch", []).append(
            "Built crypto exchange, wallet, and custody backends in \\textbf{Python} "
            "(production-scale web services; Flask-style APIs at unicorn scale)."
        )

    if "docker" in t:
        out["resume_skills_add"].append("docker")
    if "kubernetes" in t or re.search(r"\bk8s\b", t):
        out["resume_skills_add"].append("kubernetes")
    if "terraform" in t:
        out["resume_skills_add"].append("terraform")
    if "argocd" in t or "argo cd" in t or "gitops" in t:
        out["resume_skills_add"].extend(["argocd", "gitops"])
    if "prometheus" in t:
        out["resume_skills_add"].append("prometheus")
    if "pgbouncer" in t or "pg bouncer" in t:
        out["resume_skills_add"].append("pgbouncer")
    if "ci/cd" in t or "ci cd" in t:
        out["resume_skills_add"].append("ci/cd")

    if "database scaling" in t or "pgbouncer" in t or "pg bouncer" in t:
        out["extra_bullets"].setdefault("CoinSwitch", []).append(
            "Improved PostgreSQL scalability using \\textbf{PgBouncer}, "
            "\\textbf{Prometheus}, Dockerized services, and ECS deployment patterns."
        )

    # Explicit lines: bridge: kubernetes -> ecs
    for m in re.finditer(
        r"bridge:\s*(\w+)\s*[-→>]+\s*(\w+)", text, re.I
    ):
        out["skill_bridges"][m.group(1).lower()] = m.group(2).lower()

    for m in re.finditer(r"add skill:\s*(\w+)", text, re.I):
        out["resume_skills_add"].append(m.group(1).lower())

    for line in _feedback_lines(text):
        low = line.lower().strip("-*• ")
        if low.startswith(("add ", "mention ", "highlight ")):
            candidates = _known_skill_mentions(line)
            out["resume_skills_add"].extend(candidates)
        if low.startswith(("add these as skills", "skills:", "add skills:")):
            fragment = re.sub(r"^(add these as skills|add skills|skills)\s*:?", "", line, flags=re.I)
            out["resume_skills_add"].extend(_split_skill_list(fragment))

    years = re.search(r"(\d+)\+?\s*years?\s+python", t)
    if years:
        out["summary_extra"] = (
            f"Over {years.group(1)}+ years building production-scale Python web applications."
        )

    return out


def _feedback_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip().strip("-*•").strip()
        if line:
            lines.append(line)
    return lines


def _split_skill_list(text: str) -> list[str]:
    parts = re.split(r"[,;/]|\band\b", text, flags=re.I)
    return [p.strip().lower() for p in parts if 1 < len(p.strip()) <= 40]


def _known_skill_mentions(text: str) -> list[str]:
    known = (
        "terraform",
        "argocd",
        "argo cd",
        "gitops",
        "kubernetes",
        "k8s",
        "docker",
        "prometheus",
        "grafana",
        "pgbouncer",
        "pg bouncer",
        "ecs",
        "eks",
        "aws",
        "ci/cd",
    )
    found = []
    low = text.lower()
    for skill in known:
        if skill in low:
            found.append(skill.replace("argo cd", "argocd").replace("pg bouncer", "pgbouncer"))
    return found


def _merge_parsed(a: dict, b: dict) -> dict:
    out = {
        "resume_skills_add": _uniq_list(
            a.get("resume_skills_add", []) + b.get("resume_skills_add", [])
        ),
        "skill_bridges": {**a.get("skill_bridges", {}), **b.get("skill_bridges", {})},
        "extra_bullets": dict(a.get("extra_bullets", {})),
        "skills_line_add": _uniq_list(
            a.get("skills_line_add", []) + b.get("skills_line_add", [])
        ),
        "summary_extra": b.get("summary_extra") or a.get("summary_extra", ""),
    }
    for comp, bl in b.get("extra_bullets", {}).items():
        out["extra_bullets"].setdefault(comp, [])
        out["extra_bullets"][comp] = _uniq_list(
            out["extra_bullets"][comp] + bl
        )
    return out


def _uniq_list(items: list) -> list:
    seen: set[str] = set()
    out = []
    for x in items:
        k = str(x).lower()
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out
