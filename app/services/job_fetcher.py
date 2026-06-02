"""Fetch job pages — HTTP + Playwright for JS-rendered ATS (Rippling, etc.)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.services.ai_service import ai_unavailable_message, get_ai_service
from app.services.browser_fetcher import (
    browser_fetch_mode,
    fetch_rendered_page,
    is_playwright_available,
    prefer_browser,
    should_use_browser,
)
from app.services.html_metadata import extract_page_metadata, html_stats
from app.services.jd_schema import job_profile_to_jd_text, normalize_job_profile
from app.services.board_fetchers.common import title_from_slug_path

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
TIMEOUT = 25.0
MAX_HTML_CHARS = 48_000


def _visible_text_from_html(html: str, rendered_text: str = "") -> str:
    from app.services.board_fetchers.common import strip_html

    if rendered_text and len(rendered_text.split()) >= 40:
        return rendered_text[:14000]
    meta = extract_page_metadata(html[:MAX_HTML_CHARS])
    body = strip_html(html)
    combined = f"{meta}\n\n{body}".strip() if meta else body
    return combined[:14000]


def fetch_job_page_text(url: str, *, allow_browser: bool = False) -> str:
    """Download job page and return plain text — no LLM extract (fast crawl path)."""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if allow_browser:
        html, _method, rendered, _warn = _download_page(url)
    else:
        html = _download_httpx(url)
        rendered = ""
    return _visible_text_from_html(html, rendered)


def fetch_job_from_url(
    url: str,
    *,
    usage_meta: dict[str, str] | None = None,
    skip_title_gate: bool = False,
) -> dict[str, Any]:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    host = (urlparse(url).netloc or "").lower()

    ai = get_ai_service()
    if not ai.available:
        return _fetch_without_ai(url, ai_unavailable_message())

    fetch_method = "httpx"
    rendered_text = ""
    warnings_prefetch: list[str] = []

    try:
        html, fetch_method, rendered_text, warnings_prefetch = _download_page(url)
    except Exception as e:
        return _error_payload(url, f"Could not fetch page: {e}")

    html_slice = html[:MAX_HTML_CHARS]
    metadata = extract_page_metadata(html_slice)
    if rendered_text:
        metadata = (
            f"{metadata}\n\nRENDERED PAGE TEXT (browser — use this for requirements):\n"
            f"{rendered_text[:25000]}"
        )
    stats = html_stats(html_slice)
    if rendered_text:
        stats = {
            **stats,
            "rendered_text_words": len(rendered_text.split()),
            "fetch_method": fetch_method,
        }
    else:
        stats["fetch_method"] = fetch_method

    meta = usage_meta or {}
    if not skip_title_gate:
        from app.services.pre_llm_gate import (
            page_text_for_gate,
            pre_llm_title_gate_enabled,
            pre_llm_title_passes,
        )

        if pre_llm_title_gate_enabled():
            gate_text = page_text_for_gate(html_slice, rendered_text, metadata)
            gate_title = (meta.get("role_title") or "").strip()
            ok_gate, skip_reason = pre_llm_title_passes(
                gate_title, gate_text, defer_short_text=False
            )
            if not ok_gate:
                return _skip_llm_payload(
                    url,
                    skip_reason=skip_reason,
                    fetch_method=fetch_method,
                    stats=stats,
                    listing_title=gate_title,
                )

    try:
        extracted = ai.extract_job_from_page(
            url, html_slice, html_metadata=metadata, usage_meta=usage_meta
        )
    except Exception as e:
        return _payload_from_downloaded_page(
            url,
            html=html,
            fetch_method=fetch_method,
            rendered_text=rendered_text,
            warnings_prefetch=warnings_prefetch,
            llm_error=e,
        )

    llm_prompt = ai.preview_extract_job(url, html_slice, html_metadata=metadata)
    llm_prompt["html_stats"] = stats
    llm_prompt["provider"] = ai.provider
    llm_prompt["model"] = ai.model

    job_profile = normalize_job_profile(extracted)
    company = job_profile["company"]
    role_title = job_profile["job_title"]
    jd_text = job_profile_to_jd_text(job_profile)

    warnings = list(warnings_prefetch)
    if fetch_method == "httpx" and stats.get("likely_js_shell"):
        warnings.append(
            "Page HTML has almost no visible text (JS-rendered). "
            "Install Playwright: ./scripts/install-browser-deps.sh"
        )
    if len(jd_text) < 80:
        warnings.append(
            "Job description may be incomplete — paste full JD manually if needed."
        )
    if not company:
        warnings.append("Company not found — enter manually.")
    if not role_title:
        warnings.append("Role title not found — enter manually.")
    if "linkedin.com" in host and len(jd_text) < 80:
        warnings.append(
            "LinkedIn often blocks bots — paste the JD manually if empty."
        )

    ok = len(jd_text) >= 80 and bool(company) and bool(role_title)

    apply_blockers: list[str] = []

    status_msg = f"Loaded via {ai.provider} ({fetch_method}) from {host}"
    if fetch_method == "playwright":
        status_msg += f" · {stats.get('rendered_text_words', 0)} words from rendered page"

    return {
        "ok": ok,
        "job_link": url,
        "company": company,
        "role_title": role_title,
        "job_profile": job_profile,
        "jd_text": jd_text,
        "warnings": warnings,
        "source": host,
        "extractor": ai.provider,
        "fetch_method": fetch_method,
        "apply_blockers": apply_blockers,
        "llm_prompt": llm_prompt,
        "html_stats": stats,
        "status_message": status_msg,
        "llm_error": "",
        "used_fallback": False,
    }


def _download_page(url: str) -> tuple[str, str, str, list[str]]:
    """Returns (html, method, rendered_text, warnings)."""
    warnings: list[str] = []
    mode = browser_fetch_mode()

    if mode == "always" or (mode == "auto" and prefer_browser(url)):
        if is_playwright_available():
            try:
                html, text = fetch_rendered_page(url)
                return html, "playwright", text, warnings
            except Exception as e:
                warnings.append(f"Browser fetch failed ({e}); trying HTTP.")
        else:
            warnings.append(
                "Playwright not installed — run ./scripts/install-browser-deps.sh "
                "for Rippling/JS job pages."
            )

    html = _download_httpx(url)
    stats = html_stats(html[:MAX_HTML_CHARS])

    if should_use_browser(url, stats):
        if is_playwright_available():
            try:
                html, text = fetch_rendered_page(url)
                return html, "playwright", text, warnings
            except Exception as e:
                warnings.append(f"Browser fallback failed: {e}")
        else:
            warnings.append(
                "Page needs a browser (JS-rendered). "
                "Run: ./scripts/install-browser-deps.sh"
            )

    return html, "httpx", "", warnings


def _llm_error_kind(exc: Exception | None) -> str:
    if exc is None:
        return ""
    msg = str(exc).lower()
    if "402" in msg or "insufficient balance" in msg:
        return "insufficient_balance"
    if "401" in msg or "invalid api key" in msg or "authentication" in msg:
        return "auth"
    if "429" in msg or "rate limit" in msg:
        return "rate_limit"
    return "llm_failed"


def _friendly_llm_message(exc: Exception, *, provider: str = "DeepSeek") -> str:
    kind = _llm_error_kind(exc)
    if kind == "insufficient_balance":
        return (
            f"{provider} balance is too low for extraction. "
            "Top up at https://platform.deepseek.com or set OPENAI_API_KEY in .env, "
            "then restart the app."
        )
    if kind == "auth":
        return (
            f"{provider} API key was rejected. Check DEEPSEEK_API_KEY (or OPENAI_API_KEY) in .env."
        )
    if kind == "rate_limit":
        return f"{provider} rate limit hit — wait a minute and try again."
    return f"{provider} extraction failed: {exc}"


def _skip_llm_payload(
    url: str,
    *,
    skip_reason: str,
    fetch_method: str,
    stats: dict[str, Any],
    listing_title: str = "",
) -> dict[str, Any]:
    host = (urlparse(url).netloc or "").lower()
    title = listing_title or title_from_slug_path(urlparse(url).path) or "Job posting"
    company = host.removeprefix("www.") if host else ""
    return {
        "ok": False,
        "skipped_llm": True,
        "skip_reason": skip_reason,
        "job_link": url,
        "company": company,
        "role_title": title,
        "job_profile": {"skip_gate": "pre_llm", "skip_reason": skip_reason},
        "jd_text": "",
        "warnings": [f"LLM skipped (title gate): {skip_reason}"],
        "source": host,
        "extractor": "none",
        "fetch_method": fetch_method,
        "apply_blockers": [],
        "llm_prompt": None,
        "html_stats": stats,
        "status_message": f"Skipped extract_job — {skip_reason}",
        "llm_error": "",
        "used_fallback": False,
    }


def _payload_from_downloaded_page(
    url: str,
    *,
    html: str,
    fetch_method: str,
    rendered_text: str = "",
    warnings_prefetch: list[str] | None = None,
    llm_error: Exception | None = None,
    no_ai_message: str | None = None,
) -> dict[str, Any]:
    host = (urlparse(url).netloc or "").lower()
    jd_text = _visible_text_from_html(html, rendered_text)
    title = title_from_slug_path(urlparse(url).path) or "Job posting"
    company = host.removeprefix("www.") if host else ""
    profile = normalize_job_profile(
        {"company": company, "job_title": title, "jd_text": jd_text}
    )
    stats = html_stats(html[:MAX_HTML_CHARS])
    if rendered_text:
        stats = {
            **stats,
            "rendered_text_words": len(rendered_text.split()),
            "fetch_method": fetch_method,
        }
    else:
        stats["fetch_method"] = fetch_method

    warnings = list(warnings_prefetch or [])
    if llm_error is not None:
        ai = get_ai_service()
        provider = (ai.provider or "DeepSeek").capitalize() if ai.provider != "none" else "DeepSeek"
        warnings.append(_friendly_llm_message(llm_error, provider=provider))
    elif no_ai_message:
        warnings.append(no_ai_message)

    if len(jd_text) < 80:
        warnings.append("Job description may be incomplete — paste the full JD manually.")

    kind = _llm_error_kind(llm_error)
    status = f"Loaded page text without AI ({fetch_method}) from {host}"
    if kind == "insufficient_balance":
        status = "Page downloaded — raw text only (DeepSeek balance too low)"

    return {
        "ok": len(jd_text) >= 80 and bool(company) and bool(title),
        "job_link": url,
        "company": company,
        "role_title": title,
        "job_profile": profile,
        "jd_text": jd_text,
        "warnings": warnings,
        "source": host,
        "extractor": "none",
        "fetch_method": fetch_method,
        "apply_blockers": [],
        "llm_prompt": None,
        "html_stats": stats,
        "status_message": status,
        "llm_error": kind,
        "used_fallback": True,
    }


def _fetch_without_ai(url: str, message: str) -> dict[str, Any]:
    try:
        html, fetch_method, rendered_text, warnings_prefetch = _download_page(url)
    except Exception as e:
        return _error_payload(url, f"Could not fetch page: {e}")

    return _payload_from_downloaded_page(
        url,
        html=html,
        fetch_method=fetch_method,
        rendered_text=rendered_text,
        warnings_prefetch=warnings_prefetch,
        no_ai_message=message,
    )


def _download_httpx(url: str) -> str:
    with httpx.Client(
        follow_redirects=True,
        timeout=TIMEOUT,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    ) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp.text


def _error_payload(url: str, message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "job_link": url,
        "company": "",
        "role_title": "",
        "job_profile": normalize_job_profile({}),
        "jd_text": "",
        "warnings": [message],
        "source": urlparse(url).netloc or "",
        "extractor": "none",
        "fetch_method": "none",
        "apply_blockers": [],
        "llm_prompt": None,
        "html_stats": {},
        "status_message": message,
        "llm_error": "",
        "used_fallback": False,
    }
