"""Shared helpers for job board crawlers."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.services.match_config import (
    crawl_title_passes,
    min_years_for_seniority_fallback,
    seniority_include_re,
    title_include_re,
)

YEARS_RE = re.compile(
    r"\b(\d+)\+?\s*(?:-\s*(\d+)\+?)?\s*years?\b|\b(\d+)\+\s*yrs?\b",
    re.I,
)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def title_matches(title: str, context: str = "") -> bool:
    return crawl_title_passes(title, context)


def title_matches_backend(title: str, context: str = "") -> bool:
    return crawl_title_passes(title, context)


def _seniority_matches(text: str) -> bool:
    seniority = seniority_include_re()
    if seniority and seniority.search(text):
        return True
    min_years = min_years_for_seniority_fallback()
    for m in YEARS_RE.finditer(text):
        vals = [int(x) for x in m.groups() if x and x.isdigit()]
        if vals and max(vals) >= min_years:
            return True
    return False


def strip_html(html: str) -> str:
    html = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.I | re.DOTALL)
    html = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.I | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def http_get(url: str, *, timeout: float = 30) -> str:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        return resp.text


def title_from_slug_path(path: str) -> str:
    """Best-effort title from URL path like /backend-engineer-acme/123."""
    path = path.strip("/")
    if not path:
        return ""
    parts = [p for p in path.split("/") if p]
    slug = parts[-2] if len(parts) >= 2 and parts[-1].isdigit() else parts[-1]
    slug = re.sub(r"-\d+$", "", slug)
    slug = re.split(r"-at-[a-z0-9-]+$", slug, maxsplit=1)[0]
    words = re.sub(r"[-_/]+", " ", slug).split()
    drop = {"pte", "ltd", "inc", "gmbh", "bv", "llc", "co", "company"}
    while words and words[-1].lower() in drop:
        words.pop()
    if len(words) > 14:
        words = words[:14]
    return " ".join(w.capitalize() for w in words)


def listing(
    *,
    job_link: str,
    title: str,
    company: str = "",
    jd_text: str = "",
    location: str = "",
    board_label: str = "",
    posted_at: str = "",
) -> dict[str, Any]:
    return {
        "job_link": job_link,
        "title": title,
        "company": company,
        "jd_text": jd_text[:12000] if jd_text else "",
        "location": location[:160] if location else "",
        "board_label": board_label,
        "source_board": board_label,
        "posted_at": posted_at[:80] if posted_at else "",
    }


JOB_LINK_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
ASSET_OR_NAV_RE = re.compile(
    r"\.(?:png|jpe?g|webp|gif|svg|ico|css|js|json|xml|txt|woff2?|ttf|map|pdf)$"
    r"|/(?:css|js|img|images|assets|static|favicon|fonts?)/",
    re.I,
)
TEXT_JOB_TITLE_RE = re.compile(
    r"\b((?:senior|sr\.?|staff|principal|lead|backend|back[- ]?end|software|"
    r"web3|defi|blockchain|protocol|distributed)[A-Za-z0-9 ,&/().+–—-]{0,180}"
    r"(?:engineer|architect|developer|lead|manager|backend|defi|blockchain|systems)"
    r"(?:[A-Za-z0-9 ,&/().+–—-]{0,120})?)",
    re.I,
)
GENERIC_LINK_TEXT = {
    "",
    "home",
    "jobs",
    "blog",
    "login",
    "post jobs",
    "employer",
    "apply filter",
    "clear filters",
    "read our blog",
    "open",
    "menu",
    "close",
}
LIST_PAGE_HINT_RE = re.compile(
    r"\b(engineering|software|backend|back[- ]?end|web3|defi|crypto|blockchain|protocol)\b",
    re.I,
)
CARD_DATE_RE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\s+\d{1,2}\b",
    re.I,
)
ROLE_START_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|backend|back[- ]?end|"
    r"software engineer|software architect|web3|defi|blockchain|protocol|"
    r"distributed systems?|technical lead|tech lead|chief technology officer|cto)\b",
    re.I,
)


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[dict[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._fallback = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attr = {k.lower(): v or "" for k, v in attrs}
        self._href = attr.get("href") or ""
        self._fallback = attr.get("title") or attr.get("aria-label") or ""
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._href is None:
            return
        text = re.sub(r"\s+", " ", " ".join(self._text).strip() or self._fallback).strip()
        self.anchors.append({"href": self._href, "text": text})
        self._href = None
        self._text = []
        self._fallback = ""


def _clean_anchor_title(text: str, path: str) -> str:
    if "/vacancies/" in path:
        return title_from_slug_path(path)
    text = re.sub(r"\s+", " ", unescape(text or "")).strip(" -|\t\r\n")
    if text.lower() in GENERIC_LINK_TEXT or len(text) < 4:
        return title_from_slug_path(path)
    date_marker = CARD_DATE_RE.search(text)
    if date_marker:
        text = text[: date_marker.start()].strip()
    role_start = ROLE_START_RE.search(text)
    if role_start and role_start.start() > 0:
        text = text[role_start.start() :].strip()
    text = re.sub(r"\s+in\s+[A-Z][A-Za-z ,&().-]{2,80}$", "", text).strip()
    if len(text) > 140:
        text = text[:140].rsplit(" ", 1)[0]
    return text


def _is_laborx_vacancy_detail(host: str, path: str) -> bool:
    if "laborx.com" not in host:
        return True
    if not path.startswith("/vacancies/"):
        return True
    return bool(re.search(r"-\d+$", path.rstrip("/"), re.I))


def _looks_like_job_or_list_link(title: str, path: str) -> bool:
    include = title_include_re()
    if (include and include.search(title)) or _seniority_matches(title):
        return True
    return bool(re.search(r"/(?:jobs?|careers?|positions?|openings?|vacanc)", path, re.I))


def _clean_text_job_title(title: str) -> str:
    title = re.sub(r"\s+", " ", unescape(title or "")).strip(" -|\t\r\n")
    for marker in (
        " Why ",
        " Apply ",
        " Learning center",
        " Jobseeker",
        " Login ",
        " Register ",
    ):
        if marker in title:
            title = title.split(marker, 1)[0].strip()
    title = re.sub(r"\s+in\s+[A-Z][A-Za-z ,&().-]{2,80}$", "", title).strip()
    if len(title) > 160:
        title = title[:160].rsplit(" ", 1)[0].strip()
    return title


def generic_job_links(
    html: str,
    base_url: str,
    *,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> list[tuple[str, str]]:
    """Return (url, title) pairs from simple HTML job lists."""
    matches = [
        (url, title)
        for url, title in generic_link_candidates(
            html, base_url, include=include, exclude=exclude
        )
        if title_matches_backend(title)
    ]
    if matches:
        return matches
    return [
        (url, title)
        for url, title in generic_text_job_candidates(html, base_url)
        if title_matches_backend(title)
    ]


def generic_link_candidates(
    html: str,
    base_url: str,
    *,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> list[tuple[str, str]]:
    """Return plausible job/listing links before title/seniority filtering."""
    parser = _AnchorParser()
    try:
        parser.feed(html)
    except Exception:
        parser.anchors = [{"href": href, "text": ""} for href in JOB_LINK_RE.findall(html)]

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in parser.anchors:
        href = anchor.get("href", "")
        if href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(base_url, href)
        parsed = urlparse(url)
        path = parsed.path.lower()
        host = parsed.netloc.lower()
        if parsed.netloc and urlparse(base_url).netloc and parsed.netloc != urlparse(base_url).netloc:
            continue
        if ASSET_OR_NAV_RE.search(path):
            continue
        if not _is_laborx_vacancy_detail(host, path):
            continue
        if include and not any(token in path for token in include):
            continue
        if exclude and any(token in path for token in exclude):
            continue
        title = _clean_anchor_title(anchor.get("text", ""), path)
        if not title:
            continue
        if not include and not _looks_like_job_or_list_link(title, path):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append((url, title))
    return out


def generic_text_job_candidates(html: str, base_url: str) -> list[tuple[str, str]]:
    """Extract visible job titles from pages where listings are plain text/cards."""
    text = strip_html(html)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in TEXT_JOB_TITLE_RE.finditer(text):
        title = _clean_text_job_title(match.group(1))
        if not title or title.lower() in seen:
            continue
        include = title_include_re()
        if not include or not include.search(title):
            continue
        seen.add(title.lower())
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80]
        out.append((f"{base_url}#crawler-title-{slug}", title))
    return out


def generic_list_page_links(
    html: str,
    base_url: str,
    *,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> list[str]:
    """Return nearby list/category pages worth scanning for more job links."""
    out: list[str] = []
    seen: set[str] = set()
    base = base_url.split("#", 1)[0].rstrip("/")
    for url, title in generic_link_candidates(html, base_url, include=include, exclude=exclude):
        parsed = urlparse(url)
        path = parsed.path.lower()
        haystack = f"{title} {path}"
        if url.split("#", 1)[0].rstrip("/") == base:
            continue
        if title_matches_backend(title):
            continue
        if not re.search(r"/(?:jobs?|careers?|positions?|openings?|vacanc)", path, re.I):
            continue
        if not LIST_PAGE_HINT_RE.search(haystack):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out
