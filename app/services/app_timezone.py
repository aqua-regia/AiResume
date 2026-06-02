"""App display timezone (default IST / Asia/Kolkata). Storage stays UTC."""

from __future__ import annotations

import os
from datetime import datetime, timezone, timedelta
from typing import Any
from zoneinfo import ZoneInfo

_FALLBACK_IST = timezone(timedelta(hours=5, minutes=30))

# SQLite: shift UTC ISO timestamps (substr first 19 chars) to IST calendar day
SQLITE_IST_DAY_FROM_CREATED = (
    "date(datetime(substr(created_at, 1, 19), '+5 hours', '+30 minutes'))"
)
SQLITE_IST_TODAY = "date(datetime('now'), '+5 hours', '+30 minutes')"


def display_timezone_name() -> str:
    return (os.environ.get("APP_TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata").strip()


def display_tz() -> ZoneInfo | timezone:
    try:
        return ZoneInfo(display_timezone_name())
    except Exception:
        return _FALLBACK_IST


def display_now() -> datetime:
    return datetime.now(display_tz())


def display_today_str() -> str:
    return display_now().strftime("%Y-%m-%d")


def parse_utc_iso(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def format_display_datetime(value: str, *, with_label: bool = True) -> str:
    """Format stored UTC ISO for UI (default IST)."""
    dt = parse_utc_iso(value)
    if not dt:
        return str(value or "")[:19].replace("T", " ")
    local = dt.astimezone(display_tz())
    text = local.strftime("%Y-%m-%d %H:%M:%S")
    if with_label:
        tz = display_timezone_name()
        label = "IST" if tz == "Asia/Kolkata" else tz
        return f"{text} {label}"
    return text


def timezone_api_payload() -> dict[str, Any]:
    return {
        "timezone": display_timezone_name(),
        "today": display_today_str(),
        "label": "IST" if display_timezone_name() == "Asia/Kolkata" else display_timezone_name(),
    }
