"""Crawl job listings from https://web3.career (category pages + pagination)."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urljoin

from app.services.board_fetchers.common import (
    http_get,
    listing,
    strip_html,
    title_from_slug_path,
    title_matches_backend,
)

BASE = "https://web3.career"
JOB_HREF = re.compile(r'href="(/[a-z0-9][a-z0-9-]*/\d+)"', re.I)
PAGE_NUM = re.compile(r"[?&]page=(\d+)", re.I)

# Backend-focused listing paths (not the mixed homepage index)
DEFAULT_SEEDS = (
    "backend-jobs",
    "blockchain-jobs",
)


def _is_job_path(rel: str) -> bool:
    rel = rel.strip("/")
    if not rel or rel.startswith("blog"):
        return False
    parts = rel.split("/")
    return len(parts) == 2 and parts[1].isdigit()


def _listing_url(seed: str, page: int) -> str:
    """seed: '' for homepage, or 'backend-jobs' etc."""
    seed = (seed or "").strip().strip("/")
    if not seed:
        base = f"{BASE}/"
    else:
        base = f"{BASE}/{seed}"
    if page <= 1:
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}page={page}"


def _max_page_from_html(html: str) -> int:
    nums = [int(n) for n in PAGE_NUM.findall(html)]
    return max(nums) if nums else 1


def _company_from_slug(rel: str) -> str:
    slug_parts = rel.strip("/").rsplit("/", 1)[0]
    parts = slug_parts.split("-")
    drop = {"pte", "ltd", "inc", "gmbh", "bv", "llc", "co", "limited"}
    while parts and parts[-1].lower() in drop:
        parts.pop()
    if parts:
        return parts[-1].replace("-", " ").title()
    return ""


def _parse_jobs_from_html(
    html: str,
    *,
    seen: set[str],
    board_label: str,
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for rel in JOB_HREF.findall(html):
        if not _is_job_path(rel):
            continue
        link = urljoin(BASE, rel)
        if link in seen:
            continue
        title = title_from_slug_path(rel)
        if not title_matches_backend(title, _nearby_text(html, rel)):
            continue
        seen.add(link)
        company_guess = _company_from_slug(rel)
        found.append(
            listing(
                job_link=link,
                title=title,
                company=company_guess or board_label,
                board_label=board_label,
                posted_at=_posted_hint(html, rel),
            )
        )
    return found


def _posted_hint(html: str, rel: str) -> str:
    idx = html.find(rel)
    if idx < 0:
        return ""
    window = strip_html(html[max(0, idx - 300) : idx + 900])
    m = re.search(r"\b(\d+\s*(?:h|d|w|mo|days?|weeks?|months?)\s*ago?)\b", window, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d+[hdw])\b", window, re.I)
    return m.group(1) if m else ""


def _nearby_text(html: str, rel: str) -> str:
    idx = html.find(rel)
    if idx < 0:
        return ""
    return strip_html(html[max(0, idx - 500) : idx + 1200])


def _crawl_seed(
    seed: str,
    *,
    max_pages: int,
    seen: set[str],
    board_label: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        first_html = http_get(_listing_url(seed, 1))
    except Exception:
        return out

    detected = _max_page_from_html(first_html)
    page_limit = min(max(max_pages, 1), max(detected, 1))
    empty_streak = 0

    for page in range(1, page_limit + 1):
        try:
            html = first_html if page == 1 else http_get(_listing_url(seed, page))
        except Exception:
            if page == 1:
                return out
            break

        batch = _parse_jobs_from_html(html, seen=seen, board_label=board_label)
        out.extend(batch)

        if not batch:
            empty_streak += 1
            if empty_streak >= 2:
                break
        else:
            empty_streak = 0

    return out


def fetch_web3_career(source: dict[str, Any]) -> list[dict[str, Any]]:
    max_pages = int(
        source.get("max_pages") or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
    )
    raw_seeds = source.get("categories") or source.get("seeds") or os.environ.get(
        "CRAWL_WEB3_CATEGORIES", ",".join(DEFAULT_SEEDS)
    )
    if isinstance(raw_seeds, list):
        seeds = [str(s).strip().strip("/") for s in raw_seeds if s]
    else:
        seeds = [c.strip().strip("/") for c in str(raw_seeds).split(",") if c.strip()]

    crawl_homepage = str(
        source.get("crawl_homepage")
        or os.environ.get("CRAWL_WEB3_CRAWL_HOMEPAGE", "0")
    ).lower() in ("1", "true", "yes")

    board_label = source.get("company") or "web3.career"
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    if crawl_homepage:
        out.extend(
            _crawl_seed("", max_pages=max_pages, seen=seen, board_label=board_label)
        )

    for seed in seeds:
        out.extend(
            _crawl_seed(seed, max_pages=max_pages, seen=seen, board_label=board_label)
        )

    return out


def diagnose_web3_career(source: dict[str, Any]) -> dict[str, Any]:
    max_pages = int(
        source.get("max_pages") or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
    )
    raw_seeds = source.get("categories") or source.get("seeds") or os.environ.get(
        "CRAWL_WEB3_CATEGORIES", ",".join(DEFAULT_SEEDS)
    )
    if isinstance(raw_seeds, list):
        seeds = [str(s).strip().strip("/") for s in raw_seeds if s]
    else:
        seeds = [c.strip().strip("/") for c in str(raw_seeds).split(",") if c.strip()]

    crawl_homepage = str(
        source.get("crawl_homepage")
        or os.environ.get("CRAWL_WEB3_CRAWL_HOMEPAGE", "0")
    ).lower() in ("1", "true", "yes")
    if crawl_homepage:
        seeds = ["", *seeds]

    board_label = source.get("company") or "web3.career"
    totals = {
        "raw_links": 0,
        "candidate_links": 0,
        "matched_links": 0,
        "ignored_links": 0,
        "stale_links": 0,
        "duplicate_links": 0,
        "errors": 0,
    }
    seed_reports: list[dict[str, Any]] = []
    seen: set[str] = set()

    for seed in seeds:
        seed_report = {
            "label": seed or "homepage",
            "url": _listing_url(seed, 1),
            "pages_checked": 0,
            "raw_links": 0,
            "candidate_links": 0,
            "matched_links": 0,
            "ignored_links": 0,
            "stale_links": 0,
            "duplicate_links": 0,
            "errors": [],
            "sample_matches": [],
            "sample_rejections": [],
        }
        try:
            first_html = http_get(_listing_url(seed, 1))
        except Exception as e:
            seed_report["errors"].append(f"{type(e).__name__}: {e}")
            totals["errors"] += 1
            seed_reports.append(seed_report)
            continue

        detected = _max_page_from_html(first_html)
        page_limit = min(max(max_pages, 1), max(detected, 1))
        for page in range(1, page_limit + 1):
            try:
                html = first_html if page == 1 else http_get(_listing_url(seed, page))
            except Exception as e:
                seed_report["errors"].append(f"page {page}: {type(e).__name__}: {e}")
                totals["errors"] += 1
                continue
            seed_report["pages_checked"] += 1
            raw_paths = JOB_HREF.findall(html)
            seed_report["raw_links"] += len(raw_paths)
            totals["raw_links"] += len(raw_paths)
            for rel in raw_paths:
                link = urljoin(BASE, rel)
                title = title_from_slug_path(rel)
                reason = ""
                if not _is_job_path(rel):
                    reason = "not a job detail path"
                elif link in seen:
                    reason = "duplicate on board page"
                    seed_report["duplicate_links"] += 1
                    totals["duplicate_links"] += 1
                elif not title_matches_backend(title, _nearby_text(html, rel)):
                    reason = "missing title"
                seed_report["candidate_links"] += 1
                totals["candidate_links"] += 1
                if reason:
                    seed_report["ignored_links"] += 1
                    totals["ignored_links"] += 1
                    if len(seed_report["sample_rejections"]) < 8:
                        seed_report["sample_rejections"].append(
                            {"title": title or "Untitled", "reason": reason, "url": link}
                        )
                    continue
                seen.add(link)
                seed_report["matched_links"] += 1
                totals["matched_links"] += 1
                if len(seed_report["sample_matches"]) < 8:
                    seed_report["sample_matches"].append(
                        {"title": title, "posted_at": _posted_hint(html, rel), "url": link}
                    )
        seed_reports.append(seed_report)

    return {"source": board_label, "totals": totals, "seeds": seed_reports}
