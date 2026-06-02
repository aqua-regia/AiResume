"""Build discovered_jobs rows from fetch / analyze payloads."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database import (
    get_application,
    get_discovered_job,
    update_application_fields,
    update_discovered_reaction,
    update_discovered_status,
    upsert_application,
    upsert_discovered_job,
)
from app.services.job_identity import job_link_key, normalize_job_link
from app.services.resume_generator import ROOT, save_jd, slugify


def upsert_discovered_from_payload(
    *,
    job_link: str,
    company: str,
    title: str,
    jd_text: str = "",
    job_profile: dict[str, Any] | None = None,
    analysis: dict[str, Any] | None = None,
    status: str = "discovered",
) -> dict[str, Any]:
    norm_link = normalize_job_link(job_link)
    key = job_link_key(norm_link)
    profile = job_profile or {}
    jd = jd_text or ""
    fit = (analysis or {}).get("fit") or {}
    doc = {
        "job_link_key": key,
        "job_link": norm_link,
        "company": company or profile.get("company", ""),
        "job_title": title or profile.get("job_title", ""),
        "location": profile.get("location", ""),
        "remote_type": profile.get("remote_type", ""),
        "job_profile": profile,
        "jd_text": jd,
        "match_score": fit.get("score", 0),
        "match_label": fit.get("label", ""),
        "match_tone": fit.get("tone", "ok"),
        "analysis": analysis or {},
        "keywords_for_resume": profile.get("keywords_for_resume", []),
        "must_have_skills": profile.get("must_have_skills", []),
        "languages": profile.get("languages", []),
        "status": status,
    }
    return upsert_discovered_job(doc)


def mark_discovered_to_apply(job_link_key: str) -> dict[str, Any] | None:
    """Put a job in Discover → To apply (Apply-tab fetch / analyze)."""
    row = get_discovered_job(job_link_key)
    if not row:
        return None
    if (row.get("reaction") or "").strip() == "applied":
        return row
    return update_discovered_reaction(job_link_key, "liked")


def mark_discovered_as_applied(job_link_key: str) -> dict[str, Any] | None:
    """Move a discovered job into Applications as applied (today's date)."""
    row = get_discovered_job(job_link_key)
    if not row:
        return None

    company = str(row.get("company") or "").strip()
    title = str(row.get("job_title") or "").strip()
    link = normalize_job_link(str(row.get("job_link") or ""))
    jd_text = str(row.get("jd_text") or "").strip()
    analysis = row.get("analysis") if isinstance(row.get("analysis"), dict) else {}

    slug = slugify(company, title)
    jd_path = None
    if len(jd_text) >= 20:
        jd_path = save_jd(slug, jd_text, company, title)

    app = upsert_application(
        {
            "slug": slug,
            "job_link_key": job_link_key,
            "company": company,
            "role_title": title,
            "job_link": link or None,
            "jd_text": jd_text or None,
            "jd_path": str(jd_path.relative_to(ROOT)) if jd_path else None,
            "analysis": analysis or None,
            "applied_date": date.today().isoformat(),
            "status": "applied",
        }
    )

    updated = upsert_discovered_from_payload(
        job_link=link or row.get("job_link") or "",
        company=company,
        title=title,
        jd_text=jd_text,
        job_profile=row.get("job_profile"),
        analysis=analysis,
        status="applied",
    )
    update_discovered_reaction(job_link_key, "applied")
    update_discovered_status(job_link_key, "applied")
    return {"job": updated, "application": app}


def restore_application_to_tracker(slug: str) -> dict[str, Any] | None:
    """Return an applied job to the Discover list (clears applied reaction)."""
    app = get_application(slug)
    if not app:
        return None

    link = str(app.get("job_link") or "").strip()
    if not link:
        raise ValueError("Application has no job link — cannot restore to Discover")

    key = str(app.get("job_link_key") or "").strip() or job_link_key(normalize_job_link(link))
    company = str(app.get("company") or "").strip()
    title = str(app.get("role_title") or "").strip()
    jd_text = str(app.get("jd_text") or "").strip()
    analysis = app.get("analysis_json")
    if not isinstance(analysis, dict):
        analysis = {}

    existing = get_discovered_job(key) or {}
    profile = existing.get("job_profile") if isinstance(existing.get("job_profile"), dict) else {}

    discover_status = "analyzed" if analysis else str(existing.get("status") or "discovered")
    if discover_status == "applied":
        discover_status = "analyzed" if analysis else "discovered"

    job = upsert_discovered_from_payload(
        job_link=link,
        company=company,
        title=title,
        jd_text=jd_text or str(existing.get("jd_text") or ""),
        job_profile=profile,
        analysis=analysis or existing.get("analysis") or {},
        status=discover_status,
    )
    update_discovered_reaction(key, "")
    update_discovered_status(key, discover_status)

    updated_app = update_application_fields(
        slug,
        status="tracking",
        applied_date="",
    )
    return {"job": job, "application": updated_app}
