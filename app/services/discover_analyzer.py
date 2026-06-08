"""Background analyzer for discovered jobs."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from app.database import (
    discovered_job_has_analysis,
    discovered_job_has_extract,
    list_discovered_jobs_for_analysis,
    update_discovered_status,
)
from app.services.ai_service import ai_enabled, get_ai_service
from app.services.discovered_jobs import upsert_discovered_from_payload
from app.services.discovered_skip import save_skipped_discovered
from app.services.pre_llm_gate import pre_llm_title_gate_enabled, pre_llm_title_passes
from app.services.jd_analyzer import analyze_jd
from app.services.job_fetcher import fetch_job_from_url
from app.services.llm_usage import usage_meta

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop_event = threading.Event()
_state: dict[str, Any] = {
    "running": False,
    "busy": False,
    "processed": 0,
    "failed": 0,
    "skipped": 0,
    "current": "",
    "errors": [],
}


def _enabled() -> bool:
    if not ai_enabled():
        return False
    return os.environ.get("DISCOVER_AUTO_ANALYZE", "1").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _interval_seconds() -> int:
    try:
        return max(5, int(os.environ.get("DISCOVER_ANALYZE_INTERVAL_SECONDS", "20")))
    except ValueError:
        return 20


def _batch_size() -> int:
    try:
        return max(1, int(os.environ.get("DISCOVER_ANALYZE_BATCH_SIZE", "3")))
    except ValueError:
        return 3


def analysis_status() -> dict[str, Any]:
    with _lock:
        out = dict(_state)
    out["enabled"] = _enabled()
    out["ai_enabled"] = ai_enabled()
    out["interval_seconds"] = _interval_seconds()
    out["batch_size"] = _batch_size()
    return out


def start_analysis_worker() -> dict[str, Any]:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return dict(_state)
        _stop_event.clear()
        _state.update(running=True, busy=False, current="Watching discovered jobs")
        _thread = threading.Thread(target=_run, daemon=True, name="discover-analyzer")
        _thread.start()
        return dict(_state)


def _run() -> None:
    while not _stop_event.is_set():
        if not _enabled():
            _set_state(busy=False, current="Auto-analysis disabled")
            _stop_event.wait(_interval_seconds())
            continue

        ai = get_ai_service()
        if not ai.available:
            _set_state(busy=False, current="Waiting for DeepSeek API key")
            _stop_event.wait(_interval_seconds())
            continue

        batch = list_discovered_jobs_for_analysis(_batch_size())
        if not batch:
            _set_state(busy=False, current="Watching discovered jobs")
            _stop_event.wait(_interval_seconds())
            continue

        for row in batch:
            if _stop_event.is_set():
                break
            _process_one(row)


def _process_one(row: dict[str, Any]) -> None:
    key = row.get("job_link_key") or ""
    link = row.get("job_link") or ""
    company = row.get("company") or ""
    title = row.get("job_title") or ""
    if not key or not link:
        return

    try:
        if discovered_job_has_analysis(row):
            _inc("skipped")
            return

        if pre_llm_title_gate_enabled():
            ok_gate, skip_reason = pre_llm_title_passes(
                title,
                (row.get("jd_text") or "")[:12000],
                defer_short_text=True,
            )
            if not ok_gate:
                save_skipped_discovered(
                    job_link=link,
                    company=company,
                    title=title,
                    reason=skip_reason,
                    jd_text=row.get("jd_text") or "",
                    source_board=row.get("source_board") or "",
                    posted_at=row.get("posted_at") or "",
                )
                _inc("skipped")
                return

        update_discovered_status(key, "analyzing")
        _set_state(busy=True, current=f"Analyzing {company or title or key}")

        jd_text = (row.get("jd_text") or "").strip()
        profile = row.get("job_profile") or {}
        if _needs_details(jd_text, profile) and not discovered_job_has_extract(row):
            fetched = fetch_job_from_url(
                link,
                usage_meta=usage_meta(
                    source="discover_auto",
                    job_link_key=key,
                    company=company,
                    role_title=title,
                    job_link=link,
                ),
            )
            if fetched.get("skipped_llm"):
                save_skipped_discovered(
                    job_link=link,
                    company=company or fetched.get("company", ""),
                    title=title or fetched.get("role_title", ""),
                    reason=fetched.get("skip_reason") or "title gate on fetch",
                    jd_text=fetched.get("jd_text") or "",
                    source_board=row.get("source_board") or "",
                    posted_at=row.get("posted_at") or "",
                )
                _inc("skipped")
                return
            profile = fetched.get("job_profile") or profile
            company = fetched.get("company") or company or profile.get("company", "")
            title = fetched.get("role_title") or title or profile.get("job_title", "")
            jd_text = fetched.get("jd_text") or jd_text
            upsert_discovered_from_payload(
                job_link=link,
                company=company,
                title=title,
                jd_text=jd_text,
                job_profile=profile,
                analysis=row.get("analysis"),
                status="fetched",
            )

        if len(jd_text.strip()) < 20:
            raise ValueError("JD too short after fetch")

        if pre_llm_title_gate_enabled():
            ok_gate, skip_reason = pre_llm_title_passes(
                title, jd_text[:40000], defer_short_text=False
            )
            if not ok_gate:
                save_skipped_discovered(
                    job_link=link,
                    company=company,
                    title=title,
                    reason=skip_reason,
                    jd_text=jd_text,
                    source_board=row.get("source_board") or "",
                    posted_at=row.get("posted_at") or "",
                    gate="pre_llm",
                )
                _inc("skipped")
                return

        analysis = analyze_jd(
            jd_text,
            company,
            title,
            usage_meta=usage_meta(
                source="discover_auto",
                job_link_key=key,
                company=company,
                role_title=title,
                job_link=link,
            ),
        )
        upsert_discovered_from_payload(
            job_link=link,
            company=company,
            title=title,
            jd_text=jd_text,
            job_profile=profile,
            analysis=analysis,
            status="analyzed",
        )
        _inc("processed")
    except Exception as e:
        update_discovered_status(key, "analysis_failed")
        _inc("failed")
        _push_error(f"{company or title or key}: {e}")


def _needs_details(jd_text: str, profile: dict[str, Any]) -> bool:
    return len(jd_text) < 200 or not any(
        profile.get(k)
        for k in (
            "hard_requirements",
            "must_have_skills",
            "responsibilities_specific",
            "languages",
        )
    )


def _set_state(**kwargs: Any) -> None:
    with _lock:
        _state.update(kwargs)


def _inc(key: str) -> None:
    with _lock:
        _state[key] = int(_state.get(key) or 0) + 1


def _push_error(message: str) -> None:
    with _lock:
        errors = [message, *(_state.get("errors") or [])]
        _state["errors"] = errors[:10]
