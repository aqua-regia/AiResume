"""Crawl job listings from https://relocate.me/international-jobs"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urljoin

from app.services.board_fetchers.common import http_get, listing, title_matches, title_from_slug_path

BASE = "https://relocate.me"
LIST_PATH = "/international-jobs"
JOB_HREF = re.compile(
    r'href="(/[a-z-]+/[a-z0-9-]+/[a-z0-9-]+/[^"]+-\d+)"',
    re.I,
)


def fetch_relocate_me(source: dict[str, Any]) -> list[dict[str, Any]]:
    max_pages = int(
        source.get("max_pages")
        or os.environ.get("CRAWL_RELOCATE_MAX_PAGES", "8")
    )
    board_label = source.get("company") or "relocate.me"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    for page in range(1, max_pages + 1):
        url = f"{BASE}{LIST_PATH}" if page == 1 else f"{BASE}{LIST_PATH}?page={page}"
        html = http_get(url)
        paths = JOB_HREF.findall(html)
        if not paths and page > 1:
            break
        for path in paths:
            link = urljoin(BASE, path)
            if link in seen:
                continue
            seen.add(link)
            title = title_from_slug_path(path)
            if not title_matches(title):
                continue
            parts = path.strip("/").split("/")
            employer = parts[2].replace("-", " ").title() if len(parts) >= 3 else ""
            loc = f"{parts[1].title()}, {parts[0].replace('-', ' ').title()}" if len(parts) >= 2 else ""
            out.append(
                listing(
                    job_link=link,
                    title=title,
                    company=employer or board_label,
                    location=loc,
                    board_label=board_label,
                )
            )
    return out


def diagnose_relocate_me(source: dict[str, Any]) -> dict[str, Any]:
    max_pages = int(
        source.get("max_pages")
        or os.environ.get("CRAWL_RELOCATE_MAX_PAGES", "8")
    )
    board_label = source.get("company") or "relocate.me"
    seen: set[str] = set()
    sample_matches: list[dict[str, Any]] = []
    sample_rejections: list[dict[str, Any]] = []
    raw_links = 0
    included = 0
    ignored = 0
    duplicates = 0
    errors: list[str] = []
    pages_checked = 0

    for page in range(1, max_pages + 1):
        url = f"{BASE}{LIST_PATH}" if page == 1 else f"{BASE}{LIST_PATH}?page={page}"
        try:
            html = http_get(url)
        except Exception as e:
            errors.append(f"{url}: {type(e).__name__}: {e}")
            continue
        pages_checked += 1
        paths = JOB_HREF.findall(html)
        raw_links += len(paths)
        if not paths and page > 1:
            break
        for path in paths:
            link = urljoin(BASE, path)
            title = title_from_slug_path(path)
            reason = ""
            if link in seen:
                reason = "duplicate on board page"
                duplicates += 1
            elif not title_matches(title):
                reason = "missing title"
            if reason:
                ignored += 1
                if len(sample_rejections) < 8:
                    sample_rejections.append({"title": title or "Untitled", "reason": reason, "url": link})
                continue
            seen.add(link)
            included += 1
            if len(sample_matches) < 8:
                sample_matches.append({"title": title, "posted_at": "", "url": link})

    return {
        "source": board_label,
        "totals": {
            "raw_links": raw_links,
            "candidate_links": raw_links,
            "matched_links": included,
            "ignored_links": ignored,
            "stale_links": 0,
            "duplicate_links": duplicates,
            "errors": len(errors),
        },
        "seeds": [
            {
                "label": board_label,
                "url": f"{BASE}{LIST_PATH}",
                "pages_checked": pages_checked,
                "raw_links": raw_links,
                "candidate_links": raw_links,
                "matched_links": included,
                "ignored_links": ignored,
                "duplicate_links": duplicates,
                "errors": errors,
                "sample_matches": sample_matches,
                "sample_rejections": sample_rejections,
            }
        ],
    }
