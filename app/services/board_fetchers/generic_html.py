"""Generic HTML/RSS crawler for simple crypto job boards."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from app.database import get_all_discovered_job_keys
from app.services.board_fetchers.common import (
    JOB_LINK_RE,
    generic_link_candidates,
    generic_job_links,
    generic_list_page_links,
    generic_text_job_candidates,
    http_get,
    listing,
    strip_html,
    title_matches_backend,
)
from app.services.job_identity import job_link_key
from app.services.job_recency import posted_at_is_recent


def _page_url(base_url: str, page: int, page_param: str = "page") -> str:
    if "{page}" in base_url:
        return base_url.replace("{page}", str(page))
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if page <= 1 and page_param not in query:
        return base_url
    try:
        start_page = int(query.get(page_param) or "1")
    except ValueError:
        start_page = 1
    query[page_param] = str(start_page + page - 1)
    return urlunparse(parsed._replace(query=urlencode(query)))


def _default_max_pages(url: str, page_param: str = "page") -> int:
    if "{page}" in url:
        return 10
    host = (urlparse(url).netloc or "").lower()
    if "findweb3.com" in host:
        return 5
    query = dict(parse_qsl(urlparse(url).query, keep_blank_values=True))
    return 10 if page_param in query else 1


FINDWEB3_JOB_ANCHOR = re.compile(
    r'<a[^>]+href="(/job/rec[a-zA-Z0-9]+)"[^>]*>(.*?)</a>',
    re.I | re.S,
)
FINDWEB3_POSTED_RE = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\b",
    re.I,
)


def _is_findweb3_listing(url: str) -> bool:
    return "findweb3.com" in (urlparse(url).netloc or "").lower()


def _title_from_findweb3_card(raw_html: str) -> str:
    text = strip_html(raw_html)
    text = re.sub(r"\s+", " ", text).strip()
    text = FINDWEB3_POSTED_RE.sub("", text)
    text = re.sub(r"\bRemote(?:\s*-\s*[^$]+)?\b", "", text, flags=re.I)
    text = re.sub(r"\$[\d.,]+K?(?:\s*–\s*\$[\d.,]+K?)?", "", text)
    return re.sub(r"\s+", " ", text).strip()


def findweb3_job_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """Parse job cards from FindWeb3 category grids (/job/rec… links)."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for rel, inner in FINDWEB3_JOB_ANCHOR.findall(html):
        link = urljoin(base_url, rel)
        if link in seen:
            continue
        title = _title_from_findweb3_card(inner)
        if not title or len(title) < 6:
            continue
        seen.add(link)
        out.append((link, title))
    return out


def _listing_job_links(
    html: str,
    base_url: str,
    *,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> list[tuple[str, str]]:
    if _is_findweb3_listing(base_url):
        return [
            (url, title)
            for url, title in findweb3_job_links(html, base_url)
            if title_matches_backend(title)
        ]
    return generic_job_links(html, base_url, include=include, exclude=exclude)


def _text(el: ET.Element, name: str) -> str:
    child = el.find(name)
    return (child.text or "").strip() if child is not None else ""


def _fetch_rss(source: dict[str, Any]) -> list[dict[str, Any]]:
    board = source.get("board", "")
    board_label = source.get("company") or urlparse(board).netloc or "job board"
    xml = http_get(board)
    root = ET.fromstring(xml)
    out: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title = _text(item, "title")
        link = _text(item, "link")
        desc = strip_html(_text(item, "description"))
        if not title_matches_backend(title, desc[:2000]) or not link:
            continue
        out.append(
            listing(
                job_link=link,
                title=title,
                company=board_label,
                jd_text=desc,
                board_label=board_label,
                posted_at=_text(item, "pubDate"),
            )
        )
    return out


def fetch_generic_html(source: dict[str, Any]) -> list[dict[str, Any]]:
    """Best-effort crawler for boards that expose normal links or RSS."""
    board = str(source.get("board") or source.get("url") or "").strip()
    if not board:
        return []
    if "rss" in board.lower() or "atom" in board.lower():
        return _fetch_rss(source)

    seeds = _source_seeds(source)
    if len(seeds) > 1:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for seed in seeds:
            for row in _fetch_html_seed(source, seed):
                key = job_link_key(row["job_link"])
                if key in seen:
                    continue
                seen.add(key)
                out.append(row)
        return out
    return _fetch_html_seed(source, seeds[0])


def _source_seeds(source: dict[str, Any]) -> list[dict[str, Any]]:
    seeds = [
        s
        for s in source.get("urls", [])
        if isinstance(s, dict) and s.get("enabled", True) and (s.get("url") or s.get("board"))
    ]
    if seeds:
        return seeds
    return [
        {
            "url": source.get("board") or source.get("url") or "",
            "max_pages": source.get("max_pages")
            or _default_max_pages(
                str(source.get("board") or source.get("url") or ""),
                str(source.get("page_param") or "page"),
            ),
            "page_param": source.get("page_param") or "page",
            "link_include": source.get("link_include") or source.get("path_include") or "",
            "link_exclude": source.get("link_exclude") or "",
            "stop_when_seen": source.get("stop_when_seen", True),
            "use_browser": source.get("use_browser", False),
            "scroll_steps": source.get("scroll_steps") or 0,
        }
    ]


def _fetch_html_seed(source: dict[str, Any], seed: dict[str, Any]) -> list[dict[str, Any]]:
    board = str(seed.get("url") or seed.get("board") or "").strip()
    if not board:
        return []
    board_label = source.get("company") or urlparse(board).netloc or "job board"
    seed_label = str(seed.get("label") or "").strip()
    page_param = str(seed.get("page_param") or source.get("page_param") or "page")
    max_pages = int(
        seed.get("max_pages")
        or source.get("max_pages")
        or _default_max_pages(board, page_param)
    )
    stop_when_seen = bool(seed.get("stop_when_seen", source.get("stop_when_seen", True)))
    existing = get_all_discovered_job_keys() if stop_when_seen else set()
    include = tuple(
        x.strip().lower()
        for x in str(
            seed.get("link_include")
            or source.get("link_include")
            or source.get("path_include")
            or ""
        ).split(",")
        if x.strip()
    )
    exclude = tuple(
        x.strip().lower()
        for x in str(seed.get("link_exclude") or source.get("link_exclude") or "").split(",")
        if x.strip()
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    empty_streak = 0

    for page in range(1, max_pages + 1):
        url = _page_url(board, page, page_param=page_param)
        try:
            html = _fetch_listing_html(
                url,
                use_browser=bool(seed.get("use_browser") or seed.get("scroll_steps")),
                scroll_steps=int(seed.get("scroll_steps") or 0),
            )
        except Exception:
            if page == 1:
                raise
            break

        batch = []
        hit_existing = False
        for scan_url, scan_html in _html_pages_to_scan(source, seed, url, html):
            for link, title in _listing_job_links(
                scan_html,
                scan_url,
                include=include,
                exclude=exclude,
            ):
                if link in seen:
                    continue
                seen.add(link)
                key = job_link_key(link)
                if stop_when_seen and key in existing:
                    hit_existing = True
                    break
                batch.append(
                    listing(
                        job_link=link,
                        title=title,
                        company=board_label,
                        board_label=f"{board_label} · {seed_label}" if seed_label else board_label,
                        posted_at=_posted_hint(scan_html, link),
                    )
                )
            if hit_existing:
                break
        out.extend(batch)
        if hit_existing:
            break

        if not batch:
            empty_streak += 1
            if empty_streak >= 2:
                break
        else:
            empty_streak = 0

    return out


def _fetch_listing_html(url: str, *, use_browser: bool = False, scroll_steps: int = 0) -> str:
    if use_browser:
        from app.services.browser_fetcher import fetch_rendered_page

        html, _text = fetch_rendered_page(url, scroll_steps=scroll_steps)
        return html
    return http_get(url)


def _html_pages_to_scan(
    source: dict[str, Any],
    seed: dict[str, Any],
    url: str,
    html: str,
) -> list[tuple[str, str]]:
    pages = [(url, html)]
    follow = seed.get("follow_list_links", source.get("follow_list_links", True))
    if not follow:
        return pages
    max_follow = int(seed.get("max_follow_links") or source.get("max_follow_links") or 2)
    include = tuple(
        x.strip().lower()
        for x in str(
            seed.get("link_include")
            or source.get("link_include")
            or source.get("path_include")
            or ""
        ).split(",")
        if x.strip()
    )
    exclude = tuple(
        x.strip().lower()
        for x in str(seed.get("link_exclude") or source.get("link_exclude") or "").split(",")
        if x.strip()
    )
    for follow_url in generic_list_page_links(html, url, include=include, exclude=exclude)[
        :max_follow
    ]:
        try:
            pages.append(
                (
                    follow_url,
                    _fetch_listing_html(
                        follow_url,
                        use_browser=bool(seed.get("use_browser") or seed.get("scroll_steps")),
                        scroll_steps=int(seed.get("scroll_steps") or 0),
                    ),
                )
            )
        except Exception:
            continue
    if _is_job_detail_url(url):
        return pages

    detail_limit = _detail_follow_limit(source, seed, url)
    if detail_limit <= 0:
        return pages

    detail_urls: list[str] = []
    seen_detail_urls = {url.split("#", 1)[0].rstrip("/")}
    for scan_url, scan_html in list(pages):
        for detail_url, _title in generic_job_links(
            scan_html, scan_url, include=include, exclude=exclude
        ):
            normalized = detail_url.split("#", 1)[0].rstrip("/")
            if normalized in seen_detail_urls:
                continue
            seen_detail_urls.add(normalized)
            detail_urls.append(detail_url)
            if len(detail_urls) >= detail_limit:
                break
        if len(detail_urls) >= detail_limit:
            break

    for detail_url in detail_urls:
        try:
            pages.append(
                (
                    detail_url,
                    _fetch_listing_html(
                        detail_url,
                        use_browser=bool(seed.get("use_browser") or seed.get("scroll_steps")),
                        scroll_steps=int(seed.get("scroll_steps") or 0),
                    ),
                )
            )
        except Exception:
            continue
    return pages


def _detail_follow_limit(source: dict[str, Any], seed: dict[str, Any], url: str) -> int:
    configured = seed.get("max_detail_follow_links", source.get("max_detail_follow_links"))
    if configured is not None:
        try:
            return max(0, int(configured))
        except (TypeError, ValueError):
            return 0
    if "crypto.jobs" in urlparse(url).netloc.lower():
        return 3
    return 0


def _is_job_detail_url(url: str) -> bool:
    path = urlparse(url).path.strip("/").lower()
    parts = [p for p in path.split("/") if p]
    return len(parts) >= 2 and parts[0] in {"job", "jobs"}


def diagnose_generic_html(source: dict[str, Any], *, max_pages: int = 2) -> dict[str, Any]:
    seeds = _source_seeds(source)
    existing = get_all_discovered_job_keys()
    seed_reports: list[dict[str, Any]] = []
    totals = {
        "raw_links": 0,
        "candidate_links": 0,
        "matched_links": 0,
        "ignored_links": 0,
        "stale_links": 0,
        "duplicate_links": 0,
        "errors": 0,
    }

    for seed in seeds:
        board = str(seed.get("url") or seed.get("board") or "").strip()
        page_param = str(seed.get("page_param") or source.get("page_param") or "page")
        pages = min(
            max_pages,
            int(seed.get("max_pages") or source.get("max_pages") or _default_max_pages(board, page_param)),
        )
        include = tuple(
            x.strip().lower()
            for x in str(
                seed.get("link_include")
                or source.get("link_include")
                or source.get("path_include")
                or ""
            ).split(",")
            if x.strip()
        )
        exclude = tuple(
            x.strip().lower()
            for x in str(seed.get("link_exclude") or source.get("link_exclude") or "").split(",")
            if x.strip()
        )
        seed_report = {
            "label": seed.get("label") or board,
            "url": board,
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
        seen_diag_links: set[str] = set()
        for page in range(1, pages + 1):
            url = _page_url(board, page, page_param=page_param)
            try:
                html = _fetch_listing_html(
                    url,
                    use_browser=bool(seed.get("use_browser") or seed.get("scroll_steps")),
                    scroll_steps=int(seed.get("scroll_steps") or 0),
                )
            except Exception as e:
                seed_report["errors"].append(f"{url}: {type(e).__name__}: {e}")
                totals["errors"] += 1
                continue

            for scan_url, scan_html in _html_pages_to_scan(source, seed, url, html):
                seed_report["pages_checked"] += 1
                raw_hrefs = [
                    href
                    for href in JOB_LINK_RE.findall(scan_html)
                    if not href.startswith(("#", "mailto:", "tel:", "javascript:"))
                ]
                seed_report["raw_links"] += len(raw_hrefs)
                totals["raw_links"] += len(raw_hrefs)

                page_matched = False
                for link, title in generic_link_candidates(
                    scan_html,
                    scan_url,
                    include=include,
                    exclude=exclude,
                ):
                    if link in seen_diag_links:
                        continue
                    seen_diag_links.add(link)
                    seed_report["candidate_links"] += 1
                    totals["candidate_links"] += 1
                    if not title_matches_backend(title):
                        seed_report["ignored_links"] += 1
                        totals["ignored_links"] += 1
                        if len(seed_report["sample_rejections"]) < 20:
                            seed_report["sample_rejections"].append(
                                {"title": title, "reason": "missing title", "url": link}
                            )
                        continue
                    posted_at = _posted_hint(scan_html, link)
                    if not posted_at_is_recent(posted_at):
                        seed_report["ignored_links"] += 1
                        totals["ignored_links"] += 1
                        seed_report["stale_links"] += 1
                        totals["stale_links"] += 1
                        if len(seed_report["sample_rejections"]) < 20:
                            seed_report["sample_rejections"].append(
                                {
                                    "title": title,
                                    "reason": f"older than configured max age ({posted_at})",
                                    "url": link,
                                }
                            )
                        continue
                    if job_link_key(link) in existing:
                        seed_report["ignored_links"] += 1
                        totals["ignored_links"] += 1
                        seed_report["duplicate_links"] += 1
                        totals["duplicate_links"] += 1
                        if len(seed_report["sample_rejections"]) < 20:
                            seed_report["sample_rejections"].append(
                                {"title": title, "reason": "already indexed", "url": link}
                            )
                        continue
                    seed_report["matched_links"] += 1
                    totals["matched_links"] += 1
                    page_matched = True
                    if len(seed_report["sample_matches"]) < 5:
                        seed_report["sample_matches"].append(
                            {"title": title, "posted_at": posted_at, "url": link}
                        )
                if page_matched:
                    continue
                for link, title in generic_text_job_candidates(scan_html, scan_url):
                    if link in seen_diag_links:
                        continue
                    seen_diag_links.add(link)
                    seed_report["candidate_links"] += 1
                    totals["candidate_links"] += 1
                    if not title_matches_backend(title):
                        seed_report["ignored_links"] += 1
                        totals["ignored_links"] += 1
                        if len(seed_report["sample_rejections"]) < 20:
                            seed_report["sample_rejections"].append(
                                {"title": title, "reason": "missing title", "url": link}
                            )
                        continue
                    seed_report["matched_links"] += 1
                    totals["matched_links"] += 1
                    if len(seed_report["sample_matches"]) < 5:
                        seed_report["sample_matches"].append(
                            {"title": title, "posted_at": "", "url": link}
                        )
        seed_reports.append(seed_report)
    return {"source": source.get("company") or source.get("id"), "totals": totals, "seeds": seed_reports}


def _posted_hint(html: str, link: str) -> str:
    """Find nearby lightweight posted date text without doing full DOM parsing."""
    idx = html.find(link)
    if idx < 0:
        path = urlparse(link).path
        if path:
            idx = html.find(path)
    if idx < 0:
        return ""
    window = strip_html(html[max(0, idx - 500) : idx + 1000])
    m = re.search(r"\b(\d+\s*(?:h|d|days?|weeks?|months?)\s*ago)\b", window, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", window)
    return m.group(1) if m else ""
