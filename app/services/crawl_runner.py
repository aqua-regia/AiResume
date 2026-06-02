"""Background job crawl — scores listings without blocking HTTP requests."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

from app.services.jd_analyzer import load_resume_text
from app.services.job_crawler import (
    _crawl_workers,
    _score_listing_row,
    new_discover_listings,
)

_lock = threading.Lock()
_run_event = threading.Event()
_run_event.set()

_state: dict[str, Any] = {
    "running": False,
    "paused": False,
    "cancelled": False,
    "listings_found": 0,
    "new_found": 0,
    "scored": 0,
    "cycle": 0,
    "max_jobs": 0,
    "errors": [],
    "current": "",
}


def _crawl_continuous() -> bool:
    return os.environ.get("CRAWL_CONTINUOUS", "1").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _crawl_interval_seconds() -> int:
    try:
        return max(15, int(os.environ.get("CRAWL_INTERVAL_SECONDS", "300")))
    except ValueError:
        return 300


def crawl_status() -> dict[str, Any]:
    with _lock:
        out = dict(_state)
    out["workers"] = _crawl_workers()
    out["fast_crawl"] = os.environ.get("CRAWL_FAST", "1").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    out["continuous"] = _crawl_continuous()
    out["interval_seconds"] = _crawl_interval_seconds()
    return out


def request_pause_crawl() -> bool:
    """Pause after in-flight work finishes; returns True if crawl was active."""
    with _lock:
        if not _state["running"] or _state.get("paused"):
            return False
        _state["paused"] = True
        _state["current"] = "Paused"
    _run_event.clear()
    return True


def request_resume_crawl() -> bool:
    """Resume a paused crawl; returns True if crawl was paused."""
    with _lock:
        if not _state["running"] or not _state.get("paused"):
            return False
        _state["paused"] = False
        _state["current"] = "Resuming…"
    _run_event.set()
    return True


def request_cancel_crawl() -> bool:
    """Stop the crawl; returns True if a crawl was running or paused."""
    with _lock:
        if not _state["running"]:
            return False
        _state["cancelled"] = True
        _state["paused"] = False
        _state["current"] = "Cancelling…"
    _run_event.set()
    return True


def _is_cancelled() -> bool:
    with _lock:
        return bool(_state.get("cancelled"))


def is_crawl_cancelled() -> bool:
    return _is_cancelled()


def wait_for_crawl_continue() -> bool:
    """Block while crawl is paused. Returns False if cancelled."""
    while True:
        with _lock:
            if _state.get("cancelled"):
                return False
            if not _state.get("running") or not _state.get("paused"):
                return True
        _run_event.wait(timeout=0.5)


def start_crawl(*, max_jobs: int | None = None) -> dict[str, Any]:
    max_jobs = max_jobs or int(os.environ.get("CRAWL_MAX_JOBS_PER_RUN", "15"))
    with _lock:
        if _state["running"]:
            if _state.get("paused"):
                _state["paused"] = False
                _state["current"] = "Resuming…"
                _run_event.set()
                return dict(_state)
            out = dict(_state)
            out["already_running"] = True
            return out
        _state.update(
            running=True,
            paused=False,
            cancelled=False,
            listings_found=0,
            new_found=0,
            scored=0,
            cycle=0,
            max_jobs=max_jobs,
            errors=[],
            current="Fetching job boards…",
        )
    _run_event.set()
    thread = threading.Thread(target=_run_crawl, args=(max_jobs,), daemon=True)
    thread.start()
    with _lock:
        return dict(_state)


def _run_crawl(max_jobs: int) -> None:
    try:
        load_resume_text()
        errors: list[str] = []
        scored = 0
        continuous = _crawl_continuous()
        interval = _crawl_interval_seconds()

        def _on_result(row: dict[str, Any], ok: bool, err: str | None) -> None:
            nonlocal scored
            if err:
                errors.append(err)
            elif ok:
                scored += 1
            company = row.get("company") or "company"
            with _lock:
                _state["scored"] = scored
                _state["errors"] = errors[:10]
                if not _state.get("paused"):
                    _state["current"] = f"Saved {scored} total — last: {company}"

        while not _is_cancelled():
            if not wait_for_crawl_continue():
                break
            with _lock:
                _state["cycle"] = int(_state.get("cycle") or 0) + 1
                cycle = _state["cycle"]
                _state["current"] = f"Cycle {cycle}: fetching job boards…"

            listings, total_found, discover_errors = new_discover_listings()
            errors = (discover_errors + errors)[:10]
            batch = listings[:max_jobs]
            workers = min(_crawl_workers(), len(batch)) if batch else 1
            with _lock:
                _state["listings_found"] = total_found
                _state["new_found"] = len(listings)
                _state["errors"] = errors[:10]
                _state["current"] = (
                    f"Cycle {cycle}: {len(listings)} new / {total_found} total listings"
                )

            if batch:
                _score_batch(batch, workers, _on_result)
            elif not continuous:
                break

            if not continuous or _is_cancelled():
                break
            if len(listings) > len(batch):
                with _lock:
                    if not _state.get("paused"):
                        _state["current"] = (
                            f"Backlog remains ({len(listings) - len(batch)} new); continuing"
                        )
                continue
            with _lock:
                if not _state.get("paused"):
                    _state["current"] = (
                        f"Watching for new jobs — next scan in {interval}s"
                    )
            if not _sleep_interruptible(interval):
                break

        with _lock:
            _state["scored"] = scored
            _state["errors"] = errors[:10]
            if _state.get("cancelled"):
                _state["current"] = "Cancelled"
            elif _state.get("paused"):
                _state["current"] = "Paused"
            else:
                _state["current"] = (
                    "Done" if not continuous else "Stopped watching for new jobs"
                )
    finally:
        with _lock:
            _state["running"] = False
            _state["paused"] = False
            _state["cancelled"] = False
        _run_event.set()


def _score_batch(batch: list[dict[str, Any]], workers: int, on_result: Any) -> None:
    if workers <= 1:
        for i, row in enumerate(batch, start=1):
            if _is_cancelled() or not wait_for_crawl_continue():
                break
            with _lock:
                if not _state.get("paused"):
                    _state["current"] = (
                        f"Fetching {i}/{len(batch)}: "
                        f"{row.get('company')} — {row.get('title')}"
                    )
            ok, err = _score_listing_row(row)
            on_result(row, ok, err)
        return

    pending = list(batch)
    in_flight: dict[Any, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while not _is_cancelled():
            if not wait_for_crawl_continue():
                break
            while pending and len(in_flight) < workers and not _is_cancelled():
                row = pending.pop(0)
                fut = pool.submit(_score_listing_row, row)
                in_flight[fut] = row
            if not in_flight and not pending:
                break
            if not in_flight:
                continue
            done, _ = wait(in_flight, timeout=0.4, return_when=FIRST_COMPLETED)
            for fut in done:
                row = in_flight.pop(fut)
                ok, err = fut.result()
                on_result(row, ok, err)


def _sleep_interruptible(seconds: int) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _is_cancelled() or not wait_for_crawl_continue():
            return False
        time.sleep(min(0.5, deadline - time.time()))
    return True
