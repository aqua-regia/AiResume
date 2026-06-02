"""Helpers for filtering stale job postings."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

RELATIVE_RE = re.compile(
    r"\b(\d+)\s*(h|hr|hrs|hour|hours|d|day|days|w|week|weeks|month|months)\s*ago\b",
    re.I,
)
MONTH_DATE_RE = re.compile(
    r"\b([A-Z][a-z]+)\s+(\d{1,2}),\s*(20\d{2})\b",
)


def max_job_age_days() -> int:
    env = os.environ.get("CRAWL_MAX_JOB_AGE_DAYS", "").strip()
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    from app.services.match_config import max_job_age_days_default

    return max_job_age_days_default()


def posted_at_is_recent(posted_at: str, *, keep_unknown: bool = True) -> bool:
    dt = parse_posted_at(posted_at)
    if dt is None:
        return keep_unknown
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_job_age_days())
    return dt >= cutoff


def parse_posted_at(posted_at: str) -> datetime | None:
    text = str(posted_at or "").strip()
    if not text:
        return None

    rel = RELATIVE_RE.search(text)
    if rel:
        n = int(rel.group(1))
        unit = rel.group(2).lower()
        if unit.startswith(("h", "hr")):
            delta = timedelta(hours=n)
        elif unit.startswith("d"):
            delta = timedelta(days=n)
        elif unit.startswith("w"):
            delta = timedelta(weeks=n)
        else:
            delta = timedelta(days=n * 30)
        return datetime.now(timezone.utc) - delta

    digits = re.fullmatch(r"\d{10,13}", text)
    if digits:
        val = int(text)
        if val > 10_000_000_000:
            val = val // 1000
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})(?:[T\s][0-9:.+-Z]+)?", text)
    if iso:
        try:
            dt = datetime.fromisoformat(iso.group(0).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            try:
                return datetime.fromisoformat(iso.group(1)).replace(tzinfo=timezone.utc)
            except ValueError:
                return None

    md = MONTH_DATE_RE.search(text)
    if md:
        try:
            return datetime.strptime(md.group(0), "%B %d, %Y").replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    return None
