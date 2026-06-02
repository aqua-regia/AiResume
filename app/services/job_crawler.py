"""Discover backend/senior roles from configured job boards → score and save."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.database import (
    discovered_job_exists,
    get_all_discovered_job_keys,
    upsert_discovered_job,
)
from app.services.board_fetchers import fetch_board_listings
from app.services.crawl_sources import (
    load_sources as load_crawl_sources,
    source_is_enabled,
)
from app.services.jd_schema import job_profile_to_jd_text, normalize_job_profile
from app.services.job_fetcher import fetch_job_from_url, fetch_job_page_text
from app.services.job_identity import job_link_key, normalize_job_link
from app.services.job_recency import posted_at_is_recent
from app.services.role_years_filter import role_years_gate


def _crawl_fast() -> bool:
    return os.environ.get("CRAWL_FAST", "1").strip().lower() in ("1", "true", "yes")


def _crawl_workers() -> int:
    try:
        n = int(os.environ.get("CRAWL_WORKERS", "3"))
        return max(1, min(n, 8))
    except ValueError:
        return 3


def _crawl_skip_existing() -> bool:
    return os.environ.get("CRAWL_SKIP_EXISTING", "1").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _crawl_allow_browser() -> bool:
    return os.environ.get("CRAWL_USE_BROWSER", "0").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _load_sources() -> list[dict[str, Any]]:
    return load_crawl_sources(for_crawl=True)


def discover_listings() -> tuple[list[dict[str, Any]], list[str]]:
    """Pull job listings from all enabled boards (boards fetched in parallel)."""
    sources = _load_sources()
    if not sources:
        return [], []

    out: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()

    def _fetch_one(src: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
        company = src.get("company", "")
        try:
            return src, fetch_board_listings(src), None
        except Exception as e:
            return src, [], f"{company} ({src.get('type')}): {e}"

    workers = min(_crawl_workers(), len(sources))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_one, src) for src in sources]
        for fut in as_completed(futures):
            src, rows, err = fut.result()
            if err:
                errors.append(err)
                continue
            company = src.get("company", "")
            stype = src.get("type", "")
            source_id = str(src.get("id") or "")
            if source_id and not source_is_enabled(source_id):
                continue
            for r in rows:
                if source_id and not source_is_enabled(source_id):
                    break
                if not posted_at_is_recent(r.get("posted_at", "")):
                    continue
                key = job_link_key(r["job_link"])
                if key in seen:
                    continue
                seen.add(key)
                if not r.get("company"):
                    r["company"] = company
                r["source_type"] = stype
                r["source_id"] = source_id
                out.append(r)
    return out, errors


def new_discover_listings() -> tuple[list[dict[str, Any]], int, list[str]]:
    """Discover boards and return only links not already in SQLite."""
    listings, errors = discover_listings()
    existing = get_all_discovered_job_keys()
    fresh = [r for r in listings if job_link_key(r["job_link"]) not in existing]
    return fresh, len(listings), errors


def score_and_save_job(
    job_link: str,
    company: str,
    title: str,
    jd_text: str = "",
    *,
    refetch: bool = False,
    fast_crawl: bool | None = None,
    posted_at: str = "",
    source_board: str = "",
) -> dict[str, Any]:
    key = job_link_key(job_link)
    norm_link = normalize_job_link(job_link)
    from app.services.llm_usage import usage_meta

    crawl_usage = usage_meta(
        source="crawl_extract",
        job_link_key=key,
        company=company,
        role_title=title,
        job_link=norm_link,
    )

    from app.services.crawl_runner import is_crawl_cancelled, wait_for_crawl_continue

    if is_crawl_cancelled() or not wait_for_crawl_continue():
        return {}

    if _crawl_skip_existing() and not refetch and discovered_job_exists(key):
        return {}

    from app.services.pre_llm_gate import pre_llm_title_gate_enabled, pre_llm_title_passes

    if pre_llm_title_gate_enabled():
        ok_gate, skip_reason = pre_llm_title_passes(
            title, jd_text[:12000], defer_short_text=True
        )
        if not ok_gate:
            from app.services.discovered_skip import save_skipped_discovered

            save_skipped_discovered(
                job_link=norm_link,
                company=company,
                title=title,
                reason=skip_reason,
                jd_text=jd_text,
                source_board=source_board,
                posted_at=posted_at,
            )
            return {}

    use_fast = _crawl_fast() if fast_crawl is None else fast_crawl

    if use_fast and (refetch or not jd_text or len(jd_text) < 80):
        jd_text = fetch_job_page_text(norm_link, allow_browser=_crawl_allow_browser())
        job_profile = normalize_job_profile(
            {"company": company, "job_title": title, "jd_text": jd_text}
        )
    elif refetch or not jd_text or len(jd_text) < 80:
        fetched = fetch_job_from_url(norm_link, usage_meta=crawl_usage)
        if fetched.get("skipped_llm"):
            from app.services.discovered_skip import save_skipped_discovered

            save_skipped_discovered(
                job_link=norm_link,
                company=company or fetched.get("company", ""),
                title=title or fetched.get("role_title", ""),
                reason=fetched.get("skip_reason") or "title gate on extract",
                jd_text=jd_text,
                source_board=source_board,
                posted_at=posted_at,
            )
            return {}
        company = fetched.get("company") or company
        title = fetched.get("role_title") or title
        jd_text = fetched.get("jd_text") or jd_text
        job_profile = fetched.get("job_profile") or normalize_job_profile({})
    else:
        job_profile = normalize_job_profile(
            {"company": company, "job_title": title, "jd_text": jd_text}
        )
        if not job_profile.get("languages"):
            if use_fast:
                jd_text = fetch_job_page_text(
                    norm_link, allow_browser=_crawl_allow_browser()
                )
                job_profile = normalize_job_profile(
                    {"company": company, "job_title": title, "jd_text": jd_text}
                )
            else:
                fetched = fetch_job_from_url(norm_link, usage_meta=crawl_usage)
                if fetched.get("skipped_llm"):
                    from app.services.discovered_skip import save_skipped_discovered

                    save_skipped_discovered(
                        job_link=norm_link,
                        company=company,
                        title=title,
                        reason=fetched.get("skip_reason") or "title gate on extract",
                        jd_text=jd_text,
                        source_board=source_board,
                        posted_at=posted_at,
                    )
                    return {}
                job_profile = fetched.get("job_profile") or job_profile
                jd_text = fetched.get("jd_text") or jd_text

    if is_crawl_cancelled() or not wait_for_crawl_continue():
        return {}

    if len(jd_text) < 40:
        jd_text = job_profile_to_jd_text(job_profile)

    if not posted_at_is_recent(posted_at):
        return {}

    years_gate = role_years_gate(title, company, jd_text)
    if not years_gate.get("keep"):
        return {}
    job_profile.setdefault("years_experience_required", {})
    job_profile["years_experience_required"]["min"] = years_gate.get("min_years")
    job_profile["years_experience_required"]["preferred"] = years_gate.get("max_years")
    notes = job_profile.setdefault("low_confidence_observations", [])
    if years_gate.get("reason"):
        notes.append(f"Experience gate: {years_gate['reason']}")

    doc = {
        "job_link_key": key,
        "job_link": norm_link,
        "company": company,
        "job_title": title,
        "location": job_profile.get("location", ""),
        "remote_type": job_profile.get("remote_type", ""),
        "job_profile": job_profile,
        "analysis": {},
        "jd_text": jd_text,
        "match_score": 0,
        "match_label": "Not analyzed yet",
        "match_tone": "ok",
        "keywords_for_resume": job_profile.get("keywords_for_resume", []),
        "must_have_skills": job_profile.get("must_have_skills", []),
        "languages": job_profile.get("languages", []),
        "status": "discovered",
        "posted_at": posted_at,
        "source_board": source_board,
    }
    return upsert_discovered_job(doc)


def _score_listing_row(row: dict[str, Any]) -> tuple[bool, str | None]:
    """Returns (saved, error_message)."""
    try:
        source_id = str(row.get("source_id") or "")
        if source_id and not source_is_enabled(source_id):
            return False, None
        saved = score_and_save_job(
            row["job_link"],
            row["company"],
            row["title"],
            row.get("jd_text", ""),
            posted_at=row.get("posted_at", ""),
            source_board=row.get("source_board") or row.get("board_label", ""),
        )
        return bool(saved), None
    except Exception as e:
        return False, f"{row.get('company')}: {row.get('title')}: {e}"


def run_crawl(*, max_jobs: int | None = None) -> dict[str, Any]:
    max_jobs = max_jobs or int(os.environ.get("CRAWL_MAX_JOBS_PER_RUN", "15"))
    listings, discover_errors = discover_listings()
    scored = 0
    errors: list[str] = list(discover_errors)
    batch = listings[:max_jobs]
    workers = min(_crawl_workers(), len(batch)) if batch else 1

    if workers <= 1:
        for row in batch:
            ok, err = _score_listing_row(row)
            if err:
                errors.append(err)
            elif ok:
                scored += 1
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_score_listing_row, row): row for row in batch}
            for fut in as_completed(futures):
                ok, err = fut.result()
                if err:
                    errors.append(err)
                elif ok:
                    scored += 1

    return {
        "listings_found": len(listings),
        "scored": scored,
        "max_jobs": max_jobs,
        "errors": errors[:10],
    }
