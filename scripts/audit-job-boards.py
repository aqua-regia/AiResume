#!/usr/bin/env python3
"""Local deterministic audit of configured job boards.

This intentionally avoids DeepSeek/LLM calls. It fetches configured listing URLs,
extracts anchors/JSON postings, classifies likely job-detail/list/pagination URLs,
and writes one Markdown report per board.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlencode, urlparse, urlunparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.crawl_sources import load_sources  # noqa: E402
from app.services.board_fetchers.common import title_from_slug_path  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
TIMEOUT = httpx.Timeout(20.0, connect=6.0, read=12.0)
DEFAULT_OUT = ROOT / "job-board-audit"


@dataclass
class Anchor:
    href: str
    text: str
    rel: str = ""


@dataclass
class PageAudit:
    url: str
    ok: bool = False
    status: int | None = None
    error: str = ""
    raw_anchor_count: int = 0
    visible_text_chars: int = 0
    job_links: list[dict[str, str]] = field(default_factory=list)
    list_links: list[dict[str, str]] = field(default_factory=list)
    pagination_links: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[Anchor] = []
        self._href = ""
        self._rel = ""
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        data = {k.lower(): v or "" for k, v in attrs}
        self._href = data.get("href", "")
        self._rel = data.get("rel", "")
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or not self._href:
            return
        text = re.sub(r"\s+", " ", " ".join(self._text)).strip()
        self.anchors.append(Anchor(self._href, text, self._rel))
        self._href = ""
        self._rel = ""
        self._text = []


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "board"


def strip_html(html: str) -> str:
    html = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.I | re.S)
    html = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def page_url(base_url: str, page: int, page_param: str = "page") -> str:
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


def source_seeds(source: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [
        row
        for row in source.get("urls", [])
        if isinstance(row, dict) and row.get("enabled", True) and (row.get("url") or row.get("board"))
    ]
    if rows:
        return rows
    return [
        {
            "id": "main",
            "label": "Main",
            "url": source.get("crawl_url") or source.get("board") or source.get("url") or "",
            "page_param": source.get("page_param") or "page",
            "link_include": source.get("link_include") or "",
            "link_exclude": source.get("link_exclude") or "",
            "max_pages": source.get("max_pages") or 1,
        }
    ]


def fetch_text(client: httpx.Client, url: str) -> tuple[int, str]:
    resp = client.get(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    resp.raise_for_status()
    return resp.status_code, resp.text


def parse_anchors(html: str, base_url: str) -> list[Anchor]:
    parser = AnchorParser()
    parser.feed(html)
    if "remoteok.com" in urlparse(base_url).netloc.lower():
        for job_id, row_html in re.findall(
            r"<tr\b[^>]*(?:id|data-id)=['\"]job-(\d+)['\"][^>]*>(.*?)</tr>",
            html,
            flags=re.I | re.S,
        ):
            href_match = re.search(r"(?:data-href|data-url)=['\"]([^'\"]+)['\"]", row_html, flags=re.I)
            href = href_match.group(1) if href_match else f"{base_url.split('#', 1)[0]}#job-{job_id}"
            cell_match = re.search(
                r"<td\b[^>]*company_and_position[^>]*>(.*?)</td>",
                row_html,
                flags=re.I | re.S,
            )
            text = strip_html(cell_match.group(1) if cell_match else row_html)
            text = re.sub(r"\b(New|Featured|Apply|View job|Remote)\b", " ", text, flags=re.I)
            text = re.sub(r"\s+", " ", text).strip()
            parser.anchors.append(Anchor(href, text or f"Remote OK job {job_id}"))
    if "weworkremotely.com" in urlparse(base_url).netloc.lower():
        for href, company, title in re.findall(
            r'href=["\'](/remote-jobs/[^"\']+)["\'][^>]*>\s*<span[^>]*class=["\']company["\'][^>]*>(.*?)</span>.*?'
            r'<span[^>]*class=["\']title["\'][^>]*>(.*?)</span>',
            html,
            flags=re.I | re.S,
        ):
            label = " - ".join(x for x in (strip_html(company), strip_html(title)) if x)
            parser.anchors.append(Anchor(href, label or title_from_slug_path(href)))
        for href in re.findall(r'href=["\'](/remote-jobs/[^"\']+)["\']', html, flags=re.I):
            parser.anchors.append(Anchor(href, title_from_slug_path(href)))
    out: list[Anchor] = []
    base_host = urlparse(base_url).netloc.lower()
    for anchor in parser.anchors:
        href = anchor.href.strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(base_url, href)
        parsed = urlparse(url)
        if base_host and parsed.netloc.lower() and parsed.netloc.lower() != base_host:
            continue
        out.append(Anchor(url, anchor.text, anchor.rel))
    return out


def clean_title(text: str, url: str) -> str:
    path = urlparse(url).path
    title = re.sub(r"\s+", " ", text or "").strip(" -|")
    if "remoteok.com" in urlparse(url).netloc.lower() and title:
        title = re.split(r"\s+(?:💰|🌎|⏰|🤓|🎪|💵|🔥|👀|✅)\s*", title, maxsplit=1)[0].strip()
    if not title or len(title) < 4 or title.lower() in {"open", "view", "details", "apply", "jobs"}:
        return title_from_slug_path(path)
    if "/vacancies/" in path:
        return title_from_slug_path(path)
    if len(title) > 120:
        title = title[:120].rsplit(" ", 1)[0]
    return title


def looks_like_job_detail(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower().rstrip("/")
    if "laborx.com" in host:
        return bool(re.search(r"^/vacancies/.+-\d+$", path))
    if "findweb3.com" in host:
        return bool(re.search(r"^/job/[^/]+$", path))
    if "remote3.co" in host:
        return bool(re.search(r"^/remote-jobs/[^/]+$", path))
    if "sailonchain.com" in host:
        if re.search(r"^/jobs/(category|skill|level|location)(?:/|$)", path):
            return False
        return bool(re.search(r"^/jobs/[^/]+$", path))
    if "weworkremotely.com" in host:
        return bool(re.search(r"^/remote-jobs/[^/]+/[^/]+$", path))
    if "web3.career" in host:
        return bool(re.search(r"^/[a-z0-9][a-z0-9-]*/\d+$", path))
    if "relocate.me" in host:
        return bool(re.search(r"^/[a-z-]+/[a-z0-9-]+/[a-z0-9-]+/.+-\d+$", path))
    if "greenhouse.io" in host or "lever.co" in host or "ashbyhq.com" in host:
        return bool(re.search(r"/(?:jobs?|postings?|posting|job)/", path))
    if "remoteok.com" in host:
        return bool(re.search(r"^/remote-[a-z0-9-]+-jobs/\d+", path) or parsed.fragment.startswith("job-"))
    if "himalayas.app" in host:
        return bool(re.search(r"/companies/.+/jobs/.+", path))
    return bool(re.search(r"/(?:jobs?|job|careers?|positions?|openings?|vacancies?)/[^/?#]+", path))


def looks_like_list_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = urlparse(url).path.lower()
    if looks_like_job_detail(url):
        return False
    if "himalayas.app" in host:
        return bool(re.search(r"^/jobs/(python|backend|web3|defi|blockchain|senior|staff|principal|back-end)", path))
    if "remote3.co" in host:
        return bool(re.search(r"^/jobs/(machine-learning-engineer|devops|data-science|java|back-end|backend|web3|blockchain|python)", path))
    if "findweb3.com" in host:
        return bool(re.search(r"^/jobs/(engineering|nft|dao|metaverse|crypto|gaming|blockchain)$", path))
    if "sailonchain.com" in host:
        if parsed.query and ("q=" in parsed.query or "location=" in parsed.query):
            return True
        return bool(re.search(r"^/jobs/(category/engineering|skill/(solidity|rust|defi))$", path))
    if "laborx.com" in host:
        return bool(re.search(r"^/vacancies/(blockchain-and-crypto|development|nft|engineering-and-architecture|mobile-apps|back-end|python|rust|golang|distributed-systems)", path))
    return bool(re.search(r"/(?:jobs?|careers?|positions?|openings?|vacancies?|categories?)(?:/|$)", path))


def looks_like_pagination(anchor: Anchor, current_url: str) -> bool:
    text = anchor.text.lower()
    parsed = urlparse(anchor.href)
    current = urlparse(current_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    current_query = dict(parse_qsl(current.query, keep_blank_values=True))
    if "next" in text or "pagination" in anchor.rel.lower() or "next" in anchor.rel.lower():
        return True
    return "page" in query and query.get("page") != current_query.get("page")


def dedupe_dicts(rows: list[dict[str, str]], key: str = "url", limit: int = 25) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        val = row.get(key, "")
        if not val or val in seen:
            continue
        seen.add(val)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def audit_html_page(client: httpx.Client, url: str, include: tuple[str, ...], exclude: tuple[str, ...]) -> PageAudit:
    audit = PageAudit(url=url)
    try:
        status, html = fetch_text(client, url)
        audit.ok = True
        audit.status = status
    except Exception as exc:
        audit.error = f"{type(exc).__name__}: {exc}"
        return audit

    visible = strip_html(html)
    anchors = parse_anchors(html, url)
    audit.raw_anchor_count = len(anchors)
    audit.visible_text_chars = len(visible)
    if len(visible) < 300 and len(anchors) < 5:
        audit.notes.append("Likely JavaScript-rendered or blocked page; HTTP had little visible content.")

    job_rows: list[dict[str, str]] = []
    list_rows: list[dict[str, str]] = []
    pages: list[str] = []
    for anchor in anchors:
        path = urlparse(anchor.href).path.lower()
        if include and not any(token in path for token in include):
            if not looks_like_pagination(anchor, url):
                continue
        if exclude and any(token in path for token in exclude):
            continue
        if looks_like_pagination(anchor, url):
            pages.append(anchor.href)
        if looks_like_job_detail(anchor.href):
            job_rows.append({"title": clean_title(anchor.text, anchor.href), "url": anchor.href})
        elif looks_like_list_url(anchor.href):
            list_rows.append({"title": clean_title(anchor.text, anchor.href), "url": anchor.href})

    audit.job_links = dedupe_dicts(job_rows, limit=30)
    audit.list_links = dedupe_dicts(list_rows, limit=20)
    audit.pagination_links = sorted(set(pages))[:12]
    return audit


def audit_greenhouse(client: httpx.Client, source: dict[str, Any]) -> dict[str, Any]:
    board = source.get("board", "")
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
    status, text = fetch_text(client, url)
    data = json.loads(text)
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    samples = [
        {"title": str(job.get("title", "")), "url": str(job.get("absolute_url") or job.get("url") or "")}
        for job in jobs[:30]
    ]
    return {"kind": "api", "url": url, "status": status, "job_count": len(jobs), "job_samples": samples}


def audit_lever(client: httpx.Client, source: dict[str, Any]) -> dict[str, Any]:
    board = source.get("board", "")
    url = f"https://api.lever.co/v0/postings/{board}?mode=json"
    status, text = fetch_text(client, url)
    data = json.loads(text)
    jobs = data if isinstance(data, list) else []
    samples = [
        {"title": str(job.get("text", "")), "url": str(job.get("hostedUrl") or job.get("applyUrl") or "")}
        for job in jobs[:30]
    ]
    return {"kind": "api", "url": url, "status": status, "job_count": len(jobs), "job_samples": samples}


def audit_ashby(client: httpx.Client, source: dict[str, Any]) -> dict[str, Any]:
    board = source.get("board", "")
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
    status, text = fetch_text(client, url)
    data = json.loads(text)
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    samples = [
        {"title": str(job.get("title", "")), "url": str(job.get("jobUrl") or job.get("applyUrl") or "")}
        for job in jobs[:30]
    ]
    return {"kind": "api", "url": url, "status": status, "job_count": len(jobs), "job_samples": samples}


def audit_source(client: httpx.Client, source: dict[str, Any], pages_per_seed: int) -> dict[str, Any]:
    stype = source.get("type", "")
    if stype == "greenhouse":
        return audit_greenhouse(client, source)
    if stype == "lever":
        return audit_lever(client, source)
    if stype == "ashby":
        return audit_ashby(client, source)

    pages: list[PageAudit] = []
    generated_next: list[str] = []
    for seed in source_seeds(source):
        seed_url = str(seed.get("url") or seed.get("board") or "").strip()
        if not seed_url:
            continue
        include = tuple(x.strip().lower() for x in str(seed.get("link_include") or "").split(",") if x.strip())
        exclude = tuple(x.strip().lower() for x in str(seed.get("link_exclude") or "").split(",") if x.strip())
        page_param = str(seed.get("page_param") or source.get("page_param") or "page")
        max_pages = max(1, min(int(seed.get("max_pages") or source.get("max_pages") or pages_per_seed), pages_per_seed))
        for page in range(1, max_pages + 1):
            url = page_url(seed_url, page, page_param=page_param)
            pages.append(audit_html_page(client, url, include, exclude))
        for page in range(max_pages + 1, max_pages + 4):
            generated_next.append(page_url(seed_url, page, page_param=page_param))

    job_links = dedupe_dicts([row for page in pages for row in page.job_links], limit=40)
    list_links = dedupe_dicts([row for page in pages for row in page.list_links], limit=30)
    pagination = sorted(set([url for page in pages for url in page.pagination_links] + generated_next))[:30]
    return {
        "kind": "html",
        "pages": pages,
        "job_count": len({row["url"] for row in job_links}),
        "job_samples": job_links,
        "list_samples": list_links,
        "next_listing_urls": pagination,
    }


def md_link(row: dict[str, str]) -> str:
    title = row.get("title") or row.get("url") or "Untitled"
    url = row.get("url") or "#"
    return f"- [{title}]({url})"


def write_report(out_dir: Path, source: dict[str, Any], result: dict[str, Any]) -> Path:
    filename = f"{slugify(str(source.get('id') or source.get('company') or 'board'))}.md"
    path = out_dir / filename
    lines: list[str] = []
    lines.append(f"# {source.get('company') or source.get('id')}")
    lines.append("")
    lines.append(f"- id: `{source.get('id', '')}`")
    lines.append(f"- type: `{source.get('type', '')}`")
    lines.append(f"- enabled: `{source.get('enabled', False)}`")
    lines.append(f"- board: `{source.get('board') or source.get('crawl_url') or ''}`")
    lines.append(f"- parser: `{result.get('kind')}`")
    lines.append(f"- detected job details: `{result.get('job_count', 0)}`")
    lines.append("")

    if result.get("kind") == "api":
        lines.append("## API Endpoint")
        lines.append("")
        lines.append(f"- url: `{result.get('url')}`")
        lines.append(f"- status: `{result.get('status')}`")
        lines.append("")
    else:
        pages: list[PageAudit] = result.get("pages", [])
        ok_pages = len([p for p in pages if p.ok])
        lines.append("## Page Fetch Summary")
        lines.append("")
        lines.append(f"- pages fetched: `{ok_pages}/{len(pages)}`")
        lines.append(f"- raw anchors: `{sum(p.raw_anchor_count for p in pages)}`")
        lines.append(f"- discovered list/category urls: `{len(result.get('list_samples', []))}`")
        lines.append(f"- next crawlable/pagination urls: `{len(result.get('next_listing_urls', []))}`")
        errors = [p for p in pages if p.error]
        if errors:
            lines.append("")
            lines.append("### Fetch Errors")
            lines.append("")
            for page in errors[:10]:
                lines.append(f"- `{page.url}`: {page.error}")
        notes = [note for p in pages for note in p.notes]
        if notes:
            lines.append("")
            lines.append("### Notes")
            lines.append("")
            for note in notes[:5]:
                lines.append(f"- {note}")

    lines.append("")
    lines.append("## Included Job Samples")
    lines.append("")
    samples = result.get("job_samples") or []
    lines.extend(md_link(row) for row in samples[:25])
    if not samples:
        lines.append("- No likely job-detail links found.")

    if result.get("kind") == "html":
        lines.append("")
        lines.append("## Next Crawlable URLs")
        lines.append("")
        next_urls = result.get("next_listing_urls") or []
        lines.extend(f"- {url}" for url in next_urls[:25])
        if not next_urls:
            lines.append("- No pagination/list-next URLs detected. For configured seeds, the script generated page URLs from the `page` query when available.")

        lines.append("")
        lines.append("## List / Category URL Samples")
        lines.append("")
        list_samples = result.get("list_samples") or []
        lines.extend(md_link(row) for row in list_samples[:20])
        if not list_samples:
            lines.append("- No list/category URLs detected.")

        lines.append("")
        lines.append("## Per-Page Details")
        lines.append("")
        for page in result.get("pages", [])[:12]:
            lines.append(f"### `{page.url}`")
            lines.append("")
            lines.append(f"- ok: `{page.ok}`")
            lines.append(f"- status: `{page.status}`")
            lines.append(f"- raw anchors: `{page.raw_anchor_count}`")
            lines.append(f"- visible text chars: `{page.visible_text_chars}`")
            lines.append(f"- job links on page: `{len(page.job_links)}`")
            lines.append(f"- list links on page: `{len(page.list_links)}`")
            lines.append("")

    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output directory")
    parser.add_argument("--pages-per-seed", type=int, default=1, help="Max pages to fetch per configured seed")
    parser.add_argument("--enabled-only", action="store_true", help="Only audit enabled boards")
    parser.add_argument("--board", action="append", default=[], help="Source id to audit; can repeat")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = load_sources()
    if args.enabled_only:
        sources = [s for s in sources if s.get("enabled")]
    if args.board:
        wanted = set(args.board)
        sources = [s for s in sources if s.get("id") in wanted]

    index_lines = ["# Job Board Audit", ""]
    index_lines.append("Deterministic local audit. No DeepSeek/LLM calls are used.")
    index_lines.append("")

    with httpx.Client(follow_redirects=True, timeout=TIMEOUT) as client:
        for source in sources:
            try:
                result = audit_source(client, source, max(1, args.pages_per_seed))
            except Exception as exc:
                result = {
                    "kind": "error",
                    "job_count": 0,
                    "job_samples": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            report = write_report(out_dir, source, result)
            index_lines.append(
                f"- [{source.get('company') or source.get('id')}]({report.name}) "
                f"- `{result.get('job_count', 0)}` jobs"
            )

    (out_dir / "_index.md").write_text("\n".join(index_lines).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote {len(sources)} board reports to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
