"""Stable job identity from URL — same posting = same slug (query params ignored)."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse, urlunparse

# Tracking params to strip (same job, different campaigns)
STRIP_QUERY_PREFIXES = ("utm_", "fbclid", "gclid", "ref", "source", "mc_", "trk")

MAX_SLUG_LEN = 24
_UUID_RE = re.compile(
    r"[0-9a-f]{8}[-_][0-9a-f]{4}[-_][0-9a-f]{4}[-_][0-9a-f]{4}[-_][0-9a-f]{12}",
    re.I,
)
_LONG_HEX_RE = re.compile(r"_[0-9a-f]{16,}(?:_[0-9a-f]+)*", re.I)
_NOISE_SEGMENTS = frozenset(
    {
        "jobs",
        "job",
        "careers",
        "positions",
        "position",
        "apply",
        "posting",
        "postings",
        "ats",
        "lever",
        "greenhouse",
        "workday",
        "view",
        "details",
        "en",
        "us",
        "uk",
    }
)


def normalize_job_link(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlparse(url)
    if p.query:
        kept = []
        for part in p.query.split("&"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            klo = k.lower()
            if any(klo.startswith(pref) for pref in STRIP_QUERY_PREFIXES):
                continue
            if klo in (
                "utm_source",
                "utm_medium",
                "utm_campaign",
                "utm_content",
                "utm_term",
            ):
                continue
            kept.append(f"{k}={v}")
        query = "&".join(sorted(kept))
    else:
        query = ""
    path = re.sub(r"/+", "/", p.path.rstrip("/")) or "/"
    normalized = urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", query, ""))
    return normalized


def _strip_uuid_segments(text: str) -> str:
    text = _UUID_RE.sub("", text)
    text = _LONG_HEX_RE.sub("", text)
    return re.sub(r"_+", "_", text).strip("_")


def job_link_key(url: str) -> str:
    """Stable key for DB — path-first, hash fallback."""
    norm = normalize_job_link(url)
    p = urlparse(norm)
    path = p.path.strip("/")
    if path:
        raw = re.sub(r"[^a-zA-Z0-9]+", "_", f"{p.netloc}_{path}").strip("_").lower()
        raw = _strip_uuid_segments(raw)
        if raw:
            return raw[:120]
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


def _cap_slug(slug: str) -> str:
    slug = re.sub(r"_+", "_", slug).strip("_").lower()
    if not slug.startswith("resume_"):
        slug = "resume_" + slug
    return slug[:MAX_SLUG_LEN].rstrip("_")


def slug_from_company_role(company: str, role: str, link_key: str = "") -> str:
    from app.services.slug_short import short_slug

    return _cap_slug(short_slug(company, role, link_key))


def slug_from_job_link(url: str, company: str = "", role: str = "") -> str:
    """Short readable slug; prefer company+role when available."""
    from app.services.slug_short import short_slug

    key = job_link_key(url)
    if company.strip() or role.strip():
        return slug_from_company_role(company, role, key)
    host = urlparse(normalize_job_link(url)).netloc.split(".")[0] or "job"
    return _cap_slug(short_slug(host, "eng", key, url))


def ai_refine_slug(url: str, company: str, role: str, proposed: str) -> str:
    """Optional LLM: shorten slug (company + role), never lengthen."""
    from app.services.ai_service import get_ai_service

    ai = get_ai_service()
    if not ai.available:
        return proposed
    from app.services.llm_usage import usage_meta

    refined = ai.refine_slug(
        normalize_job_link(url),
        company,
        role,
        proposed,
        usage_meta=usage_meta(
            source="slug_refine",
            company=company,
            role_title=role,
            job_link=url,
        ),
    )
    if not refined:
        return proposed
    if not refined.startswith("resume_"):
        refined = "resume_" + refined
    refined = _cap_slug(refined)
    if len(refined) >= len(proposed):
        return proposed
    return refined


def resolve_slug(
    job_link: str,
    company: str = "",
    role: str = "",
    use_ai: bool = True,
) -> tuple[str, str]:
    """
    Returns (slug, job_link_key).
    Same normalized link → same slug.
    """
    if not job_link.strip():
        from app.services.resume_generator import slugify

        return slugify(company, role)[:MAX_SLUG_LEN], ""

    key = job_link_key(job_link)
    slug = slug_from_job_link(job_link, company, role)
    if use_ai:
        from app.services.ai_service import get_ai_service

        if get_ai_service().available:
            slug = ai_refine_slug(job_link, company, role, slug)
    return slug, key
