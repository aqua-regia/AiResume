"""Load / save / validate job board sources for the crawler."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlparse

from app.services.match_config import search_url_keywords
from app.services.user_config import CRAWL_SOURCES_PATH, CRAWL_URLS_PATH

ROOT = Path(__file__).resolve().parents[2]
SOURCES_PATH = CRAWL_SOURCES_PATH
URL_OVERRIDES_PATH = CRAWL_URLS_PATH

# Board types → fetcher in app.services.board_fetchers
BOARD_TYPES: dict[str, dict[str, Any]] = {
    "relocate_me": {
        "label": "relocate.me",
        "description": "International jobs + relocation packages",
        "implemented": True,
        "field": "url",
        "placeholder": "https://relocate.me",
    },
    "web3_career": {
        "label": "web3.career",
        "description": "Backend/blockchain/devops categories with pagination (not mixed homepage)",
        "implemented": True,
        "field": "url",
        "placeholder": "https://web3.career",
    },
    "greenhouse": {
        "label": "Greenhouse ATS",
        "description": "Company board slug (boards-api.greenhouse.io)",
        "implemented": True,
        "field": "board",
        "placeholder": "e.g. stripe, coinbase",
    },
    "lever": {
        "label": "Lever ATS",
        "description": "Company slug on api.lever.co",
        "implemented": True,
        "field": "board",
        "placeholder": "e.g. netflix",
    },
    "ashby": {
        "label": "Ashby ATS",
        "description": "Job board slug on api.ashbyhq.com",
        "implemented": True,
        "field": "board",
        "placeholder": "e.g. notion",
    },
    "wellfound": {
        "label": "Wellfound",
        "description": "Manual — bot protection",
        "implemented": False,
        "field": "url",
        "placeholder": "https://wellfound.com",
    },
    "crypto_jobs": {
        "label": "cryptocurrencyjobs.co",
        "description": "Generic HTML/RSS crawler",
        "implemented": True,
        "field": "url",
        "placeholder": "https://cryptocurrencyjobs.co",
    },
    "generic_html": {
        "label": "Generic HTML/RSS board",
        "description": "Best-effort crawler for simple listing pages",
        "implemented": True,
        "field": "url",
        "placeholder": "https://example.com/jobs",
    },
    "linkedin": {
        "label": "LinkedIn",
        "description": "Paste job links manually",
        "implemented": False,
        "field": "url",
        "placeholder": "https://linkedin.com/jobs",
    },
    "careers_page": {
        "label": "Other job board URL",
        "description": "Reference only until a fetcher exists",
        "implemented": False,
        "field": "url",
        "placeholder": "https://example.com/jobs",
    },
}

_CATEGORY_LABELS = {
    "company_ats": "Company ATS",
    "job_board": "Job board",
    "portfolio": "VC portfolio board",
    "manual": "Manual / link only",
}
def _slug_id(company: str, stype: str, board: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", f"{company}-{stype}-{board}".lower()).strip("-")
    return base[:80] or str(uuid.uuid4())[:8]


def _crawl_url(stype: str, board: str) -> str:
    if stype == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
    if stype == "lever":
        return f"https://api.lever.co/v0/postings/{board}?mode=json"
    if stype == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{board}"
    return board


def _label_from_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.netloc or parsed.path).lower().removeprefix("www.")
    if not host:
        return "Job board"
    return host.split(":")[0]


def _path_part(parts: list[str], idx: int, fallback: str) -> str:
    return parts[idx] if len(parts) > idx else fallback


def _url_has_page(url: str, page_param: str = "page") -> bool:
    if "{page}" in url:
        return True
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    return page_param in query


def _default_max_pages(url: str, page_param: str = "page") -> int:
    return 10 if _url_has_page(url, page_param) else 1


def _infer_link_include(url: str) -> str:
    host = (urlparse(url).netloc or "").lower()
    if "crypto.jobs" in host:
        return "/jobs/"
    if "laborx.com" in host:
        return "/vacancies/"
    if "findweb3.com" in host:
        return "/job/"
    return ""


def _infer_use_browser(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return (
        "laborx.com" in host
        or "sailonchain.com" in host
        or "findweb3.com" in host
    )


def _keyword_variants(seed: dict[str, Any]) -> list[dict[str, Any]]:
    if not seed.get("expand_keywords"):
        return [seed]
    url = str(seed.get("url") or seed.get("board") or "").strip()
    if not re.search(r"backend", url, re.I):
        return [seed]

    out: list[dict[str, Any]] = []
    for keyword in search_url_keywords():
        item = dict(seed)
        item["url"] = re.sub(r"backend", keyword, url, flags=re.I)
        item["label"] = keyword
        item["id"] = keyword
        item["expand_keywords"] = False
        out.append(item)
    return out


def _infer_source_from_url(url: str) -> dict[str, Any]:
    raw_url = url.strip()
    if not raw_url:
        raise ValueError("URL is required")
    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url
    parsed = urlparse(raw_url)
    if not parsed.netloc:
        raise ValueError("Enter a valid job board URL")

    host = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.split("/") if p]
    company = _label_from_url(raw_url)
    stype = "generic_html"
    board = raw_url
    category = "job_board"
    note = "Added from URL input"

    if "greenhouse.io" in host and path_parts:
        stype = "greenhouse"
        board = path_parts[0] if "boards-api." not in host else _path_part(path_parts, 2, path_parts[-1])
        company = board
        category = "company_ats"
        note = "Greenhouse board URL"
    elif "lever.co" in host and path_parts:
        stype = "lever"
        board = path_parts[0] if "api." not in host else _path_part(path_parts, 2, path_parts[-1])
        company = board
        category = "company_ats"
        note = "Lever board URL"
    elif "ashbyhq.com" in host and path_parts:
        stype = "ashby"
        board = path_parts[0] if "api." not in host else path_parts[-1]
        company = board
        category = "company_ats"
        note = "Ashby board URL"
    elif "web3.career" in host:
        stype = "web3_career"
        company = "web3.career"
        note = "web3.career board URL"
    elif "relocate.me" in host:
        stype = "relocate_me"
        company = "relocate.me"
        note = "relocate.me board URL"
    elif "crypto.jobs" in host or "cryptocurrencyjobs.co" in host:
        stype = "crypto_jobs"
        company = company.replace("www.", "")
        note = "Crypto jobs URL"

    return {
        "company": company,
        "type": stype,
        "board": board,
        "category": category,
        "enabled": BOARD_TYPES.get(stype, {}).get("implemented", True),
        "note": note,
        "max_pages": _default_max_pages(raw_url)
        if stype in ("generic_html", "crypto_jobs")
        else None,
    }


def _load_url_overrides() -> dict[str, dict[str, Any]]:
    if not URL_OVERRIDES_PATH.exists():
        return {}
    data = json.loads(URL_OVERRIDES_PATH.read_text(encoding="utf-8"))
    rows = data.get("boards", data) if isinstance(data, dict) else data
    overrides: dict[str, dict[str, Any]] = {}
    for item in rows if isinstance(rows, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        overrides[str(item["id"])] = item
    return overrides


def _normalize_url_seed(seed: dict[str, Any], idx: int = 1) -> dict[str, Any]:
    url = str(seed.get("url") or seed.get("board") or "").strip()
    page_param = str(seed.get("page_param") or "page")
    out: dict[str, Any] = {
        "id": str(seed.get("id") or f"url-{idx}"),
        "label": str(seed.get("label") or seed.get("company") or f"URL {idx}"),
        "url": url,
        "enabled": bool(seed.get("enabled", True)),
        "max_pages": int(seed.get("max_pages") or _default_max_pages(url, page_param)),
        "pagination": str(seed.get("pagination") or "page_query"),
        "page_param": page_param,
        "stop_when_seen": bool(seed.get("stop_when_seen", True)),
        "use_browser": bool(seed.get("use_browser", _infer_use_browser(url))),
        "scroll_steps": int(seed.get("scroll_steps") or (12 if _infer_use_browser(url) else 0)),
    }
    out["link_include"] = str(seed.get("link_include") or _infer_link_include(url))
    if seed.get("link_exclude") is not None:
        out["link_exclude"] = str(seed["link_exclude"])
    return out


def _normalize_url_seeds(raw_urls: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_urls, list):
        return []
    expanded: list[dict[str, Any]] = []
    for seed in raw_urls:
        if not isinstance(seed, dict) or not str(seed.get("url") or seed.get("board") or "").strip():
            continue
        expanded.extend(_keyword_variants(seed))

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, seed in enumerate(expanded, start=1):
        row = _normalize_url_seed(seed, idx)
        key = row["url"].lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def _apply_url_override(raw: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(raw)
    if isinstance(override.get("urls"), list):
        seeds = _normalize_url_seeds(override["urls"])
        if seeds:
            merged["urls"] = seeds
            first = next((s for s in seeds if s.get("enabled")), seeds[0])
            inferred = _infer_source_from_url(first["url"])
            merged.update(
                {
                    "company": override.get("company") or raw.get("company") or inferred["company"],
                    "type": override.get("type") or raw.get("type") or inferred["type"],
                    "board": first["url"],
                    "category": override.get("category") or raw.get("category") or inferred["category"],
                    "note": override.get("note") or raw.get("note") or "Multi-URL portal",
                }
            )
    url = str(override.get("url") or override.get("board") or "").strip()
    if url:
        inferred = _infer_source_from_url(url)
        merged.update(
            {
                "company": override.get("company") or inferred["company"],
                "type": override.get("type") or inferred["type"],
                "board": inferred["board"],
                "category": override.get("category") or inferred["category"],
                "note": override.get("note") or raw.get("note") or inferred["note"],
            }
        )
    for key in (
        "company",
        "type",
        "board",
        "urls",
        "category",
        "enabled",
        "note",
        "max_pages",
        "categories",
        "link_include",
        "link_exclude",
        "crawl_homepage",
    ):
        if key in override and override[key] is not None:
            merged[key] = _normalize_url_seeds(override[key]) if key == "urls" else override[key]
    return merged


def _normalize_row(raw: dict[str, Any]) -> dict[str, Any]:
    company = str(raw.get("company", "")).strip()
    stype = str(raw.get("type", "relocate_me")).strip().lower()
    board = str(raw.get("board") or raw.get("url") or "").strip()
    meta = BOARD_TYPES.get(stype, BOARD_TYPES["careers_page"])
    implemented = bool(meta.get("implemented"))
    enabled = raw.get("enabled")
    if enabled is None:
        enabled = implemented
    else:
        enabled = bool(enabled)
    job_board_types = (
        "relocate_me",
        "web3_career",
        "wellfound",
        "crypto_jobs",
        "generic_html",
    )
    category = raw.get("category") or (
        "job_board" if stype in job_board_types else "company_ats"
    )
    row = {
        "id": raw.get("id") or _slug_id(company, stype, board),
        "company": company,
        "type": stype,
        "board": board,
        "category": category,
        "category_label": _CATEGORY_LABELS.get(category, category),
        "enabled": enabled,
        "implemented": implemented,
        "type_label": meta.get("label", stype),
        "type_description": meta.get("description", ""),
        "crawl_url": _crawl_url(stype, board),
        "note": str(raw.get("note", "")).strip(),
    }
    urls = _normalize_url_seeds(raw.get("urls"))
    if urls:
        row["urls"] = urls
        row["url_count"] = len(urls)
    if raw.get("max_pages") is not None:
        row["max_pages"] = int(raw["max_pages"])
    if raw.get("categories") is not None:
        row["categories"] = raw["categories"]
    for key in ("link_include", "link_exclude", "crawl_homepage"):
        if raw.get(key) is not None:
            row[key] = raw[key]
    return row


def load_sources(*, for_crawl: bool = False) -> list[dict[str, Any]]:
    if not SOURCES_PATH.exists():
        return []
    raw = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    overrides = _load_url_overrides()
    raw_ids = {str(r.get("id")) for r in raw if isinstance(r, dict)}
    rows = [
        _normalize_row(_apply_url_override(r, overrides.get(str(r.get("id")), {})))
        for r in raw
        if isinstance(r, dict)
    ]
    for source_id, override in overrides.items():
        if source_id in raw_ids:
            continue
        seeds = _normalize_url_seeds(override.get("urls"))
        url = str(override.get("url") or override.get("board") or "").strip()
        if not url and seeds:
            url = seeds[0]["url"]
        if not url:
            continue
        inferred = _infer_source_from_url(url)
        inferred.update({k: v for k, v in override.items() if v is not None and k != "url"})
        if seeds:
            inferred["urls"] = seeds
        inferred["id"] = source_id
        rows.append(_normalize_row(inferred))
    if for_crawl:
        return [r for r in rows if r["enabled"] and r["implemented"]]
    return rows


def source_is_enabled(source_id: str) -> bool:
    if not source_id:
        return True
    row = next((r for r in load_sources() if r["id"] == source_id), None)
    return bool(row and row["enabled"] and row["implemented"])


def save_sources(rows: list[dict[str, Any]]) -> None:
    SOURCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    out = []
    for r in rows:
        item: dict[str, Any] = {
            "id": r["id"],
            "company": r["company"],
            "type": r["type"],
            "board": r["board"],
            "category": r.get("category", "job_board"),
            "enabled": r.get("enabled", True),
        }
        if r.get("note"):
            item["note"] = r["note"]
        if r.get("max_pages") is not None:
            item["max_pages"] = r["max_pages"]
        if r.get("categories") is not None:
            item["categories"] = r["categories"]
        for key in ("link_include", "link_exclude", "crawl_homepage"):
            if r.get(key) is not None:
                item[key] = r[key]
        out.append(item)
    SOURCES_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")


def list_sources_payload() -> dict[str, Any]:
    rows = load_sources()
    active = sum(1 for r in rows if r["enabled"] and r["implemented"])
    return {
        "sources": rows,
        "types": BOARD_TYPES,
        "stats": {
            "total": len(rows),
            "active_crawl": active,
            "implemented": sum(1 for r in rows if r["implemented"]),
        },
    }


def add_source(
    *,
    company: str,
    type: str,
    board: str,
    category: str = "",
    enabled: bool | None = None,
    note: str = "",
    max_pages: int | None = None,
    categories: str = "",
) -> dict[str, Any]:
    company = company.strip()
    type = type.strip().lower()
    board = board.strip()
    if not company or not type or not board:
        raise ValueError("company, type, and board are required")
    if type not in BOARD_TYPES:
        raise ValueError(f"Unknown type: {type}")
    rows = load_sources()
    raw: dict[str, Any] = {
        "company": company,
        "type": type,
        "board": board,
        "category": category or None,
        "enabled": enabled,
        "note": note,
    }
    if max_pages is not None:
        raw["max_pages"] = max_pages
    if categories:
        raw["categories"] = categories
    row = _normalize_row(raw)
    if any(r["id"] == row["id"] for r in rows):
        raise ValueError("This source already exists")
    rows.append(row)
    save_sources(rows)
    return row


def add_source_url(url: str) -> dict[str, Any]:
    raw = _infer_source_from_url(url)
    return add_source(
        company=raw["company"],
        type=raw["type"],
        board=raw["board"],
        category=raw["category"],
        enabled=raw["enabled"],
        note=raw["note"],
        max_pages=raw.get("max_pages"),
    )


def update_source_url(
    source_id: str,
    *,
    url: str,
    company: str = "",
    enabled: bool | None = None,
) -> dict[str, Any] | None:
    if not source_id:
        return None
    inferred = _infer_source_from_url(url)
    overrides = _load_url_overrides()
    current = overrides.get(source_id, {"id": source_id})
    current.update(
        {
            "id": source_id,
            "company": company.strip() or current.get("company") or inferred["company"],
            "url": url.strip(),
            "urls": [
                _normalize_url_seed(
                    {
                        "id": source_id,
                        "label": company.strip() or current.get("company") or inferred["company"],
                        "url": url.strip(),
                        "enabled": enabled if enabled is not None else current.get("enabled", True),
                    }
                )
            ],
        }
    )
    if enabled is not None:
        current["enabled"] = bool(enabled)
    overrides[source_id] = current
    _save_url_overrides(overrides)
    return next((r for r in load_sources() if r["id"] == source_id), None)


def update_source_urls(
    source_id: str,
    *,
    urls: list[dict[str, Any]],
    company: str = "",
    enabled: bool | None = None,
) -> dict[str, Any] | None:
    if not source_id:
        return None
    seeds = _normalize_url_seeds(urls)
    if not seeds:
        raise ValueError("Add at least one crawl URL")
    overrides = _load_url_overrides()
    current = overrides.get(source_id, {"id": source_id})
    current.update(
        {
            "id": source_id,
            "company": company.strip() or current.get("company") or source_id,
            "type": current.get("type") or "generic_html",
            "urls": seeds,
            "url": seeds[0]["url"],
            "enabled": bool(enabled) if enabled is not None else bool(current.get("enabled", True)),
        }
    )
    overrides[source_id] = current
    _save_url_overrides(overrides)
    return next((r for r in load_sources() if r["id"] == source_id), None)


def _save_url_overrides(overrides: dict[str, dict[str, Any]]) -> None:
    URL_OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_description": (
            "Quick-edit crawl URLs (config/crawl_urls.json). Overrides crawl_sources.json. "
            "See config/README.md for all user-editable files."
        ),
        "boards": list(overrides.values()),
    }
    URL_OVERRIDES_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def delete_source(source_id: str) -> bool:
    changed = False

    raw_rows: list[dict[str, Any]] = []
    if SOURCES_PATH.exists():
        raw = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
        raw_rows = [r for r in raw if isinstance(r, dict)]
        new_raw_rows = [r for r in raw_rows if str(r.get("id")) != source_id]
        if len(new_raw_rows) != len(raw_rows):
            SOURCES_PATH.write_text(
                json.dumps(new_raw_rows, indent=2) + "\n", encoding="utf-8"
            )
            changed = True

    overrides = _load_url_overrides()
    if source_id in overrides:
        overrides.pop(source_id, None)
        _save_url_overrides(overrides)
        changed = True

    return changed


def update_source(source_id: str, **patch: Any) -> dict[str, Any] | None:
    if "enabled" in patch and patch["enabled"] is not None:
        overrides = _load_url_overrides()
        current = overrides.get(source_id, {"id": source_id})
        current["enabled"] = bool(patch["enabled"])
        overrides[source_id] = current
        _save_url_overrides(overrides)

    rows = load_sources()
    for i, r in enumerate(rows):
        if r["id"] != source_id:
            continue
        merged = dict(r)
        if "enabled" in patch and patch["enabled"] is not None:
            merged["enabled"] = bool(patch["enabled"])
        if "note" in patch and patch["note"] is not None:
            merged["note"] = str(patch["note"]).strip()
        rows[i] = _normalize_row({**merged, **patch})
        save_sources(rows)
        return rows[i]
    return None
