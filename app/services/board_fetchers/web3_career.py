"""Crawl job listings from https://web3.career (category pages + pagination)."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlparse

from app.services.board_fetchers.common import (
    http_get,
    listing,
    strip_html,
    title_from_slug_path,
    title_matches_backend,
)

BASE = "https://web3.career"
JOB_HREF = re.compile(r'href="(/[a-z0-9][a-z0-9-]*/\d+)"', re.I)
TABLE_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
ROW_JOB_LINK_RE = re.compile(
    r'href="(/[a-z0-9][a-z0-9-]*/\d+)"[^>]*>(.*?)</a>',
    re.I | re.S,
)
PAGE_NUM = re.compile(r"[?&]page=(\d+)", re.I)
SKIP_PATH_FRAGMENTS = ("/metana", "/bootcamp", "/advertise", "/hire", "/login")

# Backend-focused listing paths (not the mixed homepage index)
DEFAULT_SEEDS = (
    "backend-jobs",
    "blockchain-jobs",
    "defi-jobs",
)


def _is_job_path(rel: str) -> bool:
    rel = rel.strip("/")
    if not rel or rel.startswith("blog"):
        return False
    low = rel.lower()
    if any(skip in low for skip in SKIP_PATH_FRAGMENTS):
        return False
    parts = rel.split("/")
    return len(parts) == 2 and parts[1].isdigit()


def _seed_from_url(url: str) -> tuple[str, int]:
    """Return category path (e.g. backend-jobs) and starting page number."""
    parsed = urlparse(url.strip())
    path = parsed.path.strip("/")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    try:
        start_page = max(1, int(query.get("page") or "1"))
    except ValueError:
        start_page = 1
    return path, start_page


def _listing_url(seed: str, page: int, *, start_page: int = 1) -> str:
    """seed: '' for homepage, or 'backend-jobs' etc."""
    seed = (seed or "").strip().strip("/")
    if not seed:
        base = f"{BASE}/"
    else:
        base = f"{BASE}/{seed}"
    actual_page = start_page + page - 1
    if actual_page <= 1:
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}page={actual_page}"


def _max_page_from_html(html: str, *, start_page: int = 1) -> int:
    nums = [int(n) for n in PAGE_NUM.findall(html)]
    return max(nums) if nums else start_page


def _company_from_slug(rel: str) -> str:
    slug_parts = rel.strip("/").rsplit("/", 1)[0]
    parts = slug_parts.split("-")
    drop = {"pte", "ltd", "inc", "gmbh", "bv", "llc", "co", "limited"}
    while parts and parts[-1].lower() in drop:
        parts.pop()
    if parts:
        return parts[-1].replace("-", " ").title()
    return ""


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


def _parse_table_jobs_from_html(
    html: str,
    *,
    seen: set[str],
    board_label: str,
) -> list[dict[str, Any]]:
    """Parse job rows from listing tables (first column = job title link)."""
    found: list[dict[str, Any]] = []
    for row_html in TABLE_ROW_RE.findall(html):
        for rel, raw_title in ROW_JOB_LINK_RE.findall(row_html):
            if not _is_job_path(rel):
                continue
            title = strip_html(raw_title)
            if not title or len(title) < 4:
                continue
            link = urljoin(BASE, rel)
            if link in seen:
                continue
            context = _nearby_text(html, rel)
            if not title_matches_backend(title, context):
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
            break
    return found


def _parse_jobs_from_html(
    html: str,
    *,
    seen: set[str],
    board_label: str,
) -> list[dict[str, Any]]:
    table_jobs = _parse_table_jobs_from_html(html, seen=seen, board_label=board_label)
    if table_jobs:
        return table_jobs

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


def _crawl_seed(
    seed: str,
    *,
    max_pages: int,
    seen: set[str],
    board_label: str,
    start_page: int = 1,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        first_html = http_get(_listing_url(seed, 1, start_page=start_page))
    except Exception:
        return out

    detected = _max_page_from_html(first_html, start_page=start_page)
    page_limit = max(int(max_pages), detected, 1)
    empty_streak = 0

    for page in range(1, page_limit + 1):
        try:
            html = (
                first_html
                if page == 1
                else http_get(_listing_url(seed, page, start_page=start_page))
            )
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


def _seed_specs(source: dict[str, Any]) -> list[dict[str, Any]]:
    """Build crawl targets from urls[] overrides or categories config."""
    board_label = source.get("company") or "web3.career"
    default_max = int(
        source.get("max_pages") or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
    )
    url_rows = source.get("urls") or []
    specs: list[dict[str, Any]] = []
    if isinstance(url_rows, list) and url_rows:
        for row in url_rows:
            if not isinstance(row, dict) or not row.get("enabled", True):
                continue
            raw_url = str(row.get("url") or row.get("board") or "").strip()
            if not raw_url:
                continue
            seed, start_page = _seed_from_url(raw_url)
            if not seed:
                continue
            label = str(row.get("label") or seed).strip()
            max_pages = int(row.get("max_pages") or default_max)
            specs.append(
                {
                    "seed": seed,
                    "start_page": start_page,
                    "max_pages": max_pages,
                    "board_label": f"{board_label} · {label}" if label else board_label,
                }
            )
        if specs:
            return specs

    raw_seeds = source.get("categories") or source.get("seeds") or os.environ.get(
        "CRAWL_WEB3_CATEGORIES", ",".join(DEFAULT_SEEDS)
    )
    if isinstance(raw_seeds, list):
        seeds = [str(s).strip().strip("/") for s in raw_seeds if s]
    else:
        seeds = [c.strip().strip("/") for c in str(raw_seeds).split(",") if c.strip()]

    board = str(source.get("board") or "").strip()
    board_seed, fallback_start = _seed_from_url(board) if board else ("", 1)

    for seed in seeds:
        specs.append(
            {
                "seed": seed,
                "start_page": fallback_start if seed == board_seed else 1,
                "max_pages": default_max,
                "board_label": board_label,
            }
        )
    return specs


def fetch_web3_career(source: dict[str, Any]) -> list[dict[str, Any]]:
    crawl_homepage = str(
        source.get("crawl_homepage")
        or os.environ.get("CRAWL_WEB3_CRAWL_HOMEPAGE", "0")
    ).lower() in ("1", "true", "yes")

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    default_max = int(
        source.get("max_pages") or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
    )

    if crawl_homepage:
        out.extend(
            _crawl_seed(
                "",
                max_pages=default_max,
                seen=seen,
                board_label=source.get("company") or "web3.career",
            )
        )

    for spec in _seed_specs(source):
        out.extend(
            _crawl_seed(
                spec["seed"],
                max_pages=spec["max_pages"],
                seen=seen,
                board_label=spec["board_label"],
                start_page=spec.get("start_page") or 1,
            )
        )

    return out


def diagnose_web3_career(source: dict[str, Any]) -> dict[str, Any]:
    crawl_homepage = str(
        source.get("crawl_homepage")
        or os.environ.get("CRAWL_WEB3_CRAWL_HOMEPAGE", "0")
    ).lower() in ("1", "true", "yes")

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

    specs = _seed_specs(source)
    if crawl_homepage:
        specs = [
            {
                "seed": "",
                "start_page": 1,
                "max_pages": int(
                    source.get("max_pages")
                    or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
                ),
                "board_label": board_label,
            },
            *specs,
        ]

    for spec in specs:
        seed = spec["seed"]
        start_page = spec.get("start_page") or 1
        max_pages = spec.get("max_pages") or int(
            source.get("max_pages") or os.environ.get("CRAWL_WEB3_MAX_PAGES", "25")
        )
        seed_report = {
            "label": spec.get("board_label") or seed or "homepage",
            "url": _listing_url(seed, 1, start_page=start_page),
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
            first_html = http_get(_listing_url(seed, 1, start_page=start_page))
        except Exception as e:
            seed_report["errors"].append(f"{type(e).__name__}: {e}")
            totals["errors"] += 1
            seed_reports.append(seed_report)
            continue

        detected = _max_page_from_html(first_html, start_page=start_page)
        page_limit = max(int(max_pages), detected, 1)
        for page in range(1, page_limit + 1):
            try:
                html = (
                    first_html
                    if page == 1
                    else http_get(_listing_url(seed, page, start_page=start_page))
                )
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
