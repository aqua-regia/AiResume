"""Persist discovered jobs skipped before LLM (extract / analyze)."""

from __future__ import annotations

from typing import Any

from app.database import upsert_discovered_job
from app.services.job_identity import job_link_key, normalize_job_link


def save_skipped_discovered(
    *,
    job_link: str,
    company: str = "",
    title: str = "",
    reason: str,
    jd_text: str = "",
    source_board: str = "",
    posted_at: str = "",
    gate: str = "title_include",
) -> dict[str, Any]:
    """Store job in DB with status skipped_llm — visible in Metrics, hidden from analyze queue."""
    norm = normalize_job_link(job_link)
    key = job_link_key(norm)
    label = f"Skipped LLM ({gate}): {(reason or 'no match')[:200]}"
    doc = {
        "job_link_key": key,
        "job_link": norm,
        "company": company,
        "job_title": title,
        "jd_text": jd_text,
        "job_profile": {"skip_gate": gate, "skip_reason": reason},
        "analysis": {},
        "match_score": 0,
        "match_label": label,
        "match_tone": "ok",
        "status": "skipped_llm",
        "skip_reason": reason,
        "posted_at": posted_at,
        "source_board": source_board,
    }
    return upsert_discovered_job(doc)
