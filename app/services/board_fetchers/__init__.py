"""Per–job-board listing fetchers (relocate.me, web3.career, ATS APIs, …)."""

from __future__ import annotations

from typing import Any, Callable

from app.services.board_fetchers.ashby import diagnose_ashby, fetch_ashby
from app.services.board_fetchers.generic_html import diagnose_generic_html, fetch_generic_html
from app.services.board_fetchers.greenhouse import diagnose_greenhouse, fetch_greenhouse
from app.services.board_fetchers.lever import diagnose_lever, fetch_lever
from app.services.board_fetchers.relocate_me import diagnose_relocate_me, fetch_relocate_me
from app.services.board_fetchers.web3_career import diagnose_web3_career, fetch_web3_career

Listing = dict[str, Any]
Fetcher = Callable[[dict[str, Any]], list[Listing]]
Diagnoser = Callable[[dict[str, Any]], dict[str, Any]]

FETCHERS: dict[str, Fetcher] = {
    "relocate_me": fetch_relocate_me,
    "web3_career": fetch_web3_career,
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "generic_html": fetch_generic_html,
    "crypto_jobs": fetch_generic_html,
}

DIAGNOSERS: dict[str, Diagnoser] = {
    "relocate_me": diagnose_relocate_me,
    "web3_career": diagnose_web3_career,
    "greenhouse": diagnose_greenhouse,
    "lever": diagnose_lever,
    "ashby": diagnose_ashby,
    "generic_html": diagnose_generic_html,
    "crypto_jobs": diagnose_generic_html,
}


def fetch_board_listings(source: dict[str, Any]) -> list[Listing]:
    stype = source.get("type", "")
    fn = FETCHERS.get(stype)
    if not fn:
        raise ValueError(f"No fetcher for board type: {stype}")
    return fn(source)


def diagnose_board_listings(source: dict[str, Any]) -> dict[str, Any]:
    stype = source.get("type", "")
    fn = DIAGNOSERS.get(stype)
    if not fn:
        raise ValueError(f"No diagnoser for board type: {stype}")
    return fn(source)
