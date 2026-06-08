"""Fetch JS-rendered job pages with Playwright (Rippling, Lever, Greenhouse, etc.)."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse

# Hosts that almost always need a real browser
_BROWSER_HOST_FRAGMENTS = (
    "rippling.com",
    "ats.rippling",
    "jobs.lever.co",
    "lever.co/jobs",
    "greenhouse.io",
    "boards.greenhouse",
    "ashbyhq.com",
    "myworkdayjobs.com",
    "workday.com",
    "smartrecruiters.com",
    "breezy.hr",
    "comeet.com",
    "jobvite.com",
    "icims.com",
    "taleo.net",
)

# Selectors to wait for (first match wins)
_CONTENT_SELECTORS = (
    "[data-testid*='job']",
    "[class*='JobDescription']",
    "[class*='job-description']",
    "[class*='JobPosting']",
    "article",
    "main",
    "[role='main']",
)

_BROWSER_TIMEOUT_MS = 35_000
_MAX_RENDERED_TEXT = 30_000


def prefer_browser(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return any(frag in host or frag in url.lower() for frag in _BROWSER_HOST_FRAGMENTS)


def browser_fetch_mode() -> str:
    """auto | always | never — from JOB_FETCH_BROWSER env."""
    return os.environ.get("JOB_FETCH_BROWSER", "auto").strip().lower()


def is_playwright_available() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except ImportError:
        return False


def should_use_browser(url: str, httpx_stats: dict[str, Any] | None) -> bool:
    mode = browser_fetch_mode()
    if mode == "never":
        return False
    if mode == "always":
        return is_playwright_available()
    if prefer_browser(url):
        return is_playwright_available()
    if not httpx_stats:
        return False
    if httpx_stats.get("likely_js_shell"):
        return is_playwright_available()
    # Lots of words but only meta/og — body still empty of real JD structure
    words = httpx_stats.get("visible_text_words", 0)
    if words < 200 and not httpx_stats.get("has_json_ld"):
        return is_playwright_available()
    return False


def fetch_rendered_page(url: str, *, scroll_steps: int = 0) -> tuple[str, str]:
    """
    Returns (html, visible_text).
    Raises RuntimeError if Playwright/chromium unavailable.
    """
    from playwright.sync_api import sync_playwright

    html = ""
    visible = ""
    last_err: Exception | None = None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                locale="en-US",
            )
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=_BROWSER_TIMEOUT_MS)
            _wait_for_job_content(page)
            if scroll_steps > 0:
                _wait_for_listing_links(page, url)
            _scroll_page(page, scroll_steps, url)
            html = page.content()
            visible = _extract_visible_text(page)
        except Exception as e:
            last_err = e
        finally:
            browser.close()

    if not html and last_err:
        raise RuntimeError(f"Playwright fetch failed: {last_err}") from last_err
    if not html:
        raise RuntimeError("Playwright returned empty page")
    return html, visible[:_MAX_RENDERED_TEXT]


def _scroll_page(page: Any, scroll_steps: int, page_url: str = "") -> None:
    """Scroll to trigger infinite-load listing pages; stop when no new job links appear."""
    if scroll_steps <= 0:
        return
    stale = 0
    prev_count = _count_listing_job_links(page, page_url)
    for _ in range(scroll_steps):
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1200)
            page.evaluate("window.scrollBy(0, -300)")
            page.wait_for_timeout(400)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1000)
            count = _count_listing_job_links(page, page_url)
            if count <= prev_count:
                stale += 1
                if stale >= 3:
                    break
            else:
                stale = 0
                prev_count = count
        except Exception:
            return


def _count_listing_job_links(page: Any, page_url: str = "") -> int:
    try:
        return int(
            page.evaluate(
                """() => {
                  const host = location.hostname.toLowerCase();
                  const seen = new Set();
                  for (const a of document.querySelectorAll('a[href]')) {
                    try {
                      const p = new URL(a.href, location.origin).pathname;
                      if (host.includes('findweb3.com')) {
                        if (/^\\/job\\/rec[a-zA-Z0-9]+$/.test(p)) seen.add(p);
                        continue;
                      }
                      const bad = /\\/jobs\\/(category|skill|level|location)\\//;
                      if (!p.startsWith('/jobs/') || bad.test(p)) continue;
                      const parts = p.split('/').filter(Boolean);
                      if (parts.length < 2) continue;
                      seen.add(p);
                    } catch (_) {}
                  }
                  return seen.size;
                }"""
            )
            or 0
        )
    except Exception:
        return 0


def _wait_for_listing_links(page: Any, page_url: str = "") -> None:
    host = (urlparse(page_url).netloc or "").lower()
    selectors = (
        ("a[href*='/job/rec']", "main a[href*='/job/']")
        if "findweb3.com" in host
        else ("a[href*='/jobs/']",)
    )
    for sel in selectors:
        try:
            page.wait_for_selector(sel, timeout=12_000)
            page.wait_for_timeout(800)
            return
        except Exception:
            continue


def _wait_for_job_content(page: Any) -> None:
    for sel in _CONTENT_SELECTORS:
        try:
            page.wait_for_selector(sel, timeout=8_000)
            page.wait_for_timeout(800)
            return
        except Exception:
            continue
    page.wait_for_load_state("networkidle", timeout=12_000)
    page.wait_for_timeout(1500)


def _extract_visible_text(page: Any) -> str:
    for sel in _CONTENT_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                text = loc.inner_text(timeout=5_000)
                if text and len(text.split()) > 60:
                    return text.strip()
        except Exception:
            continue
    try:
        return (page.locator("body").inner_text(timeout=10_000) or "").strip()
    except Exception:
        return ""
