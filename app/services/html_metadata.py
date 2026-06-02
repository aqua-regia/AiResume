"""Extract static metadata from job page HTML when body is JS-rendered."""

from __future__ import annotations

import json
import re
from html import unescape
from typing import Any

_JSON_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.DOTALL,
)
_META_RE = re.compile(
    r'<meta\s+[^>]*(?:property|name)=["\']([^"\']+)["\'][^>]*content=["\']([^"\']*)["\']',
    re.I,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.DOTALL)
_EMBEDDED_JSON_RE = re.compile(
    r"(?:__NEXT_DATA__|__INITIAL_STATE__|window\.__PRELOADED_STATE__)\s*=\s*(\{.+?\})\s*;?\s*</",
    re.DOTALL,
)


def extract_page_metadata(html: str, max_json_chars: int = 8000) -> str:
    """Plain-text block prepended to the LLM user message."""
    parts: list[str] = []

    for m in _TITLE_RE.finditer(html):
        t = _clean_text(m.group(1))
        if t:
            parts.append(f"title: {t}")
            break

    seen_meta: set[str] = set()
    for prop, content in _META_RE.findall(html):
        key = prop.lower()
        if key not in (
            "og:title",
            "og:description",
            "description",
            "twitter:title",
            "twitter:description",
        ):
            continue
        c = _clean_text(content)
        if c and key not in seen_meta:
            seen_meta.add(key)
            parts.append(f"{key}: {c[:500]}")

    for i, block in enumerate(_JSON_LD_RE.findall(html)[:3]):
        try:
            data = json.loads(block.strip())
            snippet = json.dumps(data, ensure_ascii=False)[:max_json_chars]
            parts.append(f"json-ld[{i}]: {snippet}")
        except json.JSONDecodeError:
            parts.append(f"json-ld[{i}]: (parse error)")

    for m in _EMBEDDED_JSON_RE.finditer(html):
        raw = m.group(1)
        if len(raw) > max_json_chars:
            raw = raw[:max_json_chars] + "..."
        parts.append(f"embedded_json: {raw}")
        break

    h1s = re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.DOTALL)
    for h in h1s[:2]:
        t = _clean_text(h)
        if t:
            parts.append(f"h1: {t}")

    body_text = _strip_tags(html)
    word_count = len(body_text.split())
    parts.append(f"visible_text_word_count: {word_count}")
    if word_count < 80:
        parts.append(
            "note: Very little visible text — page likely renders JD via JavaScript."
        )

    if not parts:
        return "(no metadata found in HTML)"
    return "\n".join(parts)


def html_stats(html: str) -> dict[str, Any]:
    text = _strip_tags(html)
    words = text.split()
    return {
        "chars": len(html),
        "visible_text_words": len(words),
        "likely_js_shell": len(words) < 80,
        "has_json_ld": bool(_JSON_LD_RE.search(html)),
        "has_next_data": bool(_EMBEDDED_JSON_RE.search(html)),
    }


def _clean_text(s: str) -> str:
    s = unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()


def _strip_tags(html: str) -> str:
    html = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.I | re.DOTALL)
    html = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.I | re.DOTALL)
    return _clean_text(re.sub(r"<[^>]+>", " ", html))
