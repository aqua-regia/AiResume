"""Lever public postings API."""

from __future__ import annotations

from typing import Any

import httpx

from app.services.board_fetchers.common import (
    USER_AGENT,
    listing,
    strip_html,
    title_matches,
)


def fetch_lever(source: dict[str, Any]) -> list[dict[str, Any]]:
    board = source.get("board", "")
    company = source.get("company", board)
    url = f"https://api.lever.co/v0/postings/{board}?mode=json"
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        data = resp.json()
    jobs = []
    for j in data if isinstance(data, list) else []:
        title = j.get("text", "")
        desc = strip_html(
            (j.get("descriptionPlain") or j.get("description") or "")[:12000]
        )
        if not title_matches(title, desc[:2000]):
            continue
        link = j.get("hostedUrl") or j.get("applyUrl", "")
        if not link:
            continue
        jobs.append(
            listing(
                job_link=link,
                title=title,
                company=company,
                jd_text=desc,
                location=j.get("categories", {}).get("location", ""),
                board_label=company,
                posted_at=str(j.get("createdAt") or j.get("updatedAt") or ""),
            )
        )
    return jobs


def diagnose_lever(source: dict[str, Any]) -> dict[str, Any]:
    board = source.get("board", "")
    company = source.get("company", board)
    url = f"https://api.lever.co/v0/postings/{board}?mode=json"
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        data = resp.json()

    raw_jobs = data if isinstance(data, list) else []
    sample_matches: list[dict[str, Any]] = []
    sample_rejections: list[dict[str, Any]] = []
    included = 0
    ignored = 0
    for j in raw_jobs:
        title = j.get("text", "")
        desc = strip_html((j.get("descriptionPlain") or j.get("description") or "")[:12000])
        link = j.get("hostedUrl") or j.get("applyUrl", "")
        reason = ""
        if not title_matches(title, desc[:2000]):
            reason = "missing title"
        elif not link:
            reason = "missing job link"
        if reason:
            ignored += 1
            if len(sample_rejections) < 8:
                sample_rejections.append({"title": title or "Untitled", "reason": reason, "url": link})
            continue
        included += 1
        if len(sample_matches) < 8:
            sample_matches.append(
                {
                    "title": title,
                    "posted_at": str(j.get("createdAt") or j.get("updatedAt") or ""),
                    "url": link,
                }
            )
    return {
        "source": company,
        "totals": {
            "raw_links": len(raw_jobs),
            "candidate_links": len(raw_jobs),
            "matched_links": included,
            "ignored_links": ignored,
            "stale_links": 0,
            "duplicate_links": 0,
            "errors": 0,
        },
        "seeds": [
            {
                "label": company,
                "url": url,
                "pages_checked": 1,
                "raw_links": len(raw_jobs),
                "candidate_links": len(raw_jobs),
                "matched_links": included,
                "ignored_links": ignored,
                "errors": [],
                "sample_matches": sample_matches,
                "sample_rejections": sample_rejections,
            }
        ],
    }
