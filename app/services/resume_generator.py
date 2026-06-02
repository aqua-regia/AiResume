"""Build tailored LaTeX resume variants from base template + tagged experience."""

from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.services.feedback_processor import load_job_context

ROOT = Path(__file__).resolve().parents[2]
BASE_TEX = ROOT / "base" / "resume.tex"
from app.services.user_config import experience_json_path

CONTEXT_JSON = experience_json_path()
VARIANTS_LATEX = ROOT / "variants" / "latex"
VARIANTS_PDF = ROOT / "variants" / "pdf"
JOBS_DIR = ROOT / "jobs"
COMPILE_SCRIPT = ROOT / "scripts" / "compile-resume.sh"


def slugify(company: str, role: str) -> str:
    from app.services.slug_short import short_slug

    return short_slug(company, role)


def load_experience() -> dict[str, Any]:
    with open(CONTEXT_JSON, encoding="utf-8") as f:
        return json.load(f)


def score_bullets(jd: str, analysis: dict[str, Any]) -> list[tuple[int, dict]]:
    data = load_experience()
    jd_lower = jd.lower()
    keywords = set(analysis.get("matched_keywords_for_resume", []))
    for lang in analysis.get("languages", []):
        if isinstance(lang, dict):
            keywords.add(lang.get("name", "").lower())

    scored: list[tuple[int, dict]] = []
    for b in data["bullets"]:
        score = b.get("priority", 5)
        for tag in b.get("tags", []):
            t = tag.lower()
            if t in jd_lower or t in keywords:
                score += 8
            if t.replace(".", "") in jd_lower:
                score += 4
        scored.append((score, b))
    scored.sort(key=lambda x: -x[0])
    return scored


def pick_summary(skills_profile: str, analysis: dict[str, Any], jd: str) -> str:
    data = load_experience()
    summaries = data["summaries"]
    jd_l = jd.lower()
    if analysis.get("protobuf_or_grpc") or "golang" in jd_l or "go " in jd_l:
        return summaries.get("golang", summaries["default"])
    if any(
        l.get("name") == "JavaScript"
        for l in analysis.get("languages", [])
        if isinstance(l, dict)
    ):
        return summaries.get("javascript", summaries["default"])
    if analysis.get("aws_mentioned"):
        return summaries.get("aws_platform", summaries["default"])
    if re.search(r"product|customer|ux|farmer|user", jd, re.I):
        return summaries.get("product", summaries["default"])
    return summaries["default"]


def pick_skills(skills_profile: str, analysis: dict[str, Any], jd: str) -> dict[str, str]:
    data = load_experience()
    sk = data["skills"]
    jd_l = jd.lower()
    lang = sk["languages_default"]
    if analysis.get("protobuf_or_grpc") or re.search(r"\b(golang|go\b)", jd, re.I):
        lang = sk["languages_golang"]
    elif re.search(r"\b(javascript|node)", jd, re.I):
        lang = sk["languages_js"]
    cloud = sk["cloud_heavy"] if analysis.get("aws_mentioned") else sk["cloud_default"]
    data_line = sk["data_default"]
    domains = sk["domains_defi"] if analysis.get("is_crypto_web3") else sk["domains_fintech"]
    return {
        "languages": lang,
        "cloud": cloud,
        "data": data_line,
        "domains": domains,
    }


def _skill_bucket(skill: str) -> str:
    s = skill.lower().strip()
    cloud = {
        "terraform",
        "argocd",
        "gitops",
        "kubernetes",
        "k8s",
        "docker",
        "ecs",
        "eks",
        "prometheus",
        "grafana",
        "ci/cd",
        "codepipeline",
    }
    data = {"pgbouncer", "postgresql", "postgres", "redis", "kafka", "mongodb"}
    if s in cloud:
        return "cloud"
    if s in data:
        return "data"
    return "languages"


def _display_skill(skill: str) -> str:
    mapping = {
        "argocd": "ArgoCD",
        "gitops": "GitOps",
        "kubernetes": "Kubernetes",
        "k8s": "Kubernetes",
        "docker": "Docker",
        "ecs": "ECS",
        "eks": "EKS",
        "terraform": "Terraform",
        "prometheus": "Prometheus",
        "grafana": "Grafana",
        "pgbouncer": "PgBouncer",
        "postgresql": "PostgreSQL",
        "ci/cd": "CI/CD",
        "codepipeline": "CodePipeline",
    }
    return mapping.get(skill.lower().strip(), skill.strip())


def _bullets_for_company(
    scored: list[tuple[int, dict]], company: str, max_items: int = 5
) -> list[str]:
    company_l = company.lower()
    picked: list[str] = []
    for _, b in scored:
        if b["company"].lower() == company_l or (
            company_l in b["company"].lower()
        ):
            picked.append(b["text"])
        if len(picked) >= max_items:
            break
    return picked


def apply_feedback_to_bullets(
    bullets: list[str], feedback: str, all_scored: list[tuple[int, dict]]
) -> list[str]:
    if not feedback.strip():
        return bullets
    lines = [ln.strip() for ln in feedback.splitlines() if ln.strip()]
    result = list(bullets)
    for line in lines:
        low = line.lower()
        if low.startswith("remove:"):
            fragment = line.split(":", 1)[1].strip().lower()
            result = [b for b in result if fragment not in b.lower()]
        elif low.startswith("add:"):
            fragment = line.split(":", 1)[1].strip().lower()
            for _, b in all_scored:
                if fragment in b["text"].lower() and b["text"] not in result:
                    result.append(b["text"])
                    break
    return result[:6]


def generate_latex(
    slug: str,
    jd: str,
    analysis: dict[str, Any],
    company: str,
    feedback: str = "",
) -> Path:
    if not BASE_TEX.exists():
        raise FileNotFoundError(f"Base resume missing: {BASE_TEX}")

    base = BASE_TEX.read_text(encoding="utf-8")
    scored = score_bullets(jd, analysis)
    skills = pick_skills("default", analysis, jd)
    summary = pick_summary("default", analysis, jd)

    job_ctx = load_job_context(slug)
    if job_ctx.get("summary_extra"):
        summary = summary.rstrip() + " " + job_ctx["summary_extra"]
    for phrase in job_ctx.get("skills_line_add", []):
        bucket = _skill_bucket(str(phrase))
        display = _display_skill(str(phrase))
        if display and display.lower() not in skills[bucket].lower():
            skills[bucket] += f"; {display}"
    for phrase in job_ctx.get("resume_skills_add", []):
        bucket = _skill_bucket(str(phrase))
        display = _display_skill(str(phrase))
        if display and display.lower() not in skills[bucket].lower():
            skills[bucket] += f"; {display}"

    kelp_bullets = apply_feedback_to_bullets(
        _bullets_for_company(scored, "KelpDAO", 5), feedback, scored
    )
    viacom_bullets = apply_feedback_to_bullets(
        _bullets_for_company(scored, "Viacom18", 3), feedback, scored
    )
    cs_bullets = apply_feedback_to_bullets(
        _bullets_for_company(scored, "CoinSwitch", 6), feedback, scored
    )
    for comp, extras in job_ctx.get("extra_bullets", {}).items():
        if "coinswitch" in comp.lower():
            for b in extras:
                if b not in cs_bullets:
                    cs_bullets.insert(0, b)
        elif "kelp" in comp.lower():
            for b in extras:
                if b not in kelp_bullets:
                    kelp_bullets.insert(0, b)
        elif "viacom" in comp.lower():
            for b in extras:
                if b not in viacom_bullets:
                    viacom_bullets.insert(0, b)

    def replace_between(text: str, start: str, end: str, middle: str) -> str:
        i = text.find(start)
        if i < 0:
            return text
        j = text.find(end, i + len(start))
        if j < 0:
            return text
        return text[: i + len(start)] + middle + text[j:]

    def replace_item_list(text: str, company_marker: str, items_latex: str) -> str:
        marker = f"\\resumeSubheading\n{{{company_marker}}}"
        i = text.find(marker)
        if i < 0:
            return text
        start = text.find("\\resumeItemListStart", i)
        end = text.find("\\resumeItemListEnd", start)
        if start < 0 or end < 0:
            return text
        inner = "\n\n" + items_latex + "\n\n"
        return text[: start + len("\\resumeItemListStart")] + inner + text[end:]

    summary_block = f"\n\n\\small{{\n{summary}\n}}\n\n"
    base = replace_between(
        base, "\\section{Summary}", "\\section{Skills}", summary_block
    )

    skills_block = (
        "\n\n\\begin{itemize}[leftmargin=0.18in, itemsep=1pt, parsep=0pt, topsep=2pt, label=-]\n\n"
        f"\\item \\small{{\\textbf{{Languages \\& contracts:}} {skills['languages']}}}\n\n"
        f"\\item \\small{{\\textbf{{Cloud, reliability \\& delivery:}} {skills['cloud']}}}\n\n"
        f"\\item \\small{{\\textbf{{Data stores, APIs \\& on-chain connectivity:}} {skills['data']}}}\n\n"
        f"\\item \\small{{\\textbf{{Domains:}} {skills['domains']}}}\n\n"
        "\\end{itemize}\n\n"
    )
    base = replace_between(
        base, "\\section{Skills}", "\\section{Experience}", skills_block
    )

    def make_items(bullets: list[str]) -> str:
        return "\n".join(f"\\resumeItem{{{b}}}" for b in bullets)

    base = replace_item_list(base, "KelpDAO", make_items(kelp_bullets))
    base = replace_item_list(
        base, "Viacom18 Media Pvt. Ltd.", make_items(viacom_bullets)
    )
    base = replace_item_list(base, "CoinSwitch", make_items(cs_bullets))

    # Tailoring note in comment
    base = base.replace(
        "% Author : Syed Hassan Ashraf",
        f"% Author : Syed Hassan Ashraf\n% Tailored variant: {slug}\n% Keywords: {', '.join(analysis.get('matched_keywords_for_resume', [])[:12])}",
    )

    VARIANTS_LATEX.mkdir(parents=True, exist_ok=True)
    out = VARIANTS_LATEX / f"{slug}.tex"
    out.write_text(base, encoding="utf-8")
    return out


def save_jd(slug: str, jd: str, company: str, role: str) -> Path:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    path = JOBS_DIR / f"{slug}.md"
    path.write_text(
        f"# {company} — {role}\n\n**Slug:** `{slug}`\n\n---\n\n{jd}\n",
        encoding="utf-8",
    )
    return path


def compile_variant(slug: str) -> tuple[Path | None, str]:
    if not COMPILE_SCRIPT.exists():
        return None, "compile script missing"
    env = {**dict(__import__("os").environ), "VARIANT_MODE": "1"}
    try:
        env["OPEN_PDF"] = "0"
        proc = subprocess.run(
            ["bash", str(COMPILE_SCRIPT), "--variant", slug],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        pdf = VARIANTS_PDF / f"{slug}.pdf"
        if proc.returncode == 0 and pdf.exists():
            return pdf, proc.stdout or "OK"
        return None, (proc.stderr or proc.stdout or "compile failed")[-2000:]
    except subprocess.TimeoutExpired:
        return None, "compile timed out"
    except Exception as e:
        return None, str(e)
