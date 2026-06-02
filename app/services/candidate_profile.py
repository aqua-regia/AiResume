"""Editable candidate constraints — injected into DeepSeek analyze prompts."""

from __future__ import annotations

from pathlib import Path

from app.services.user_config import candidate_profile_path

PROFILE_PATH = candidate_profile_path()

_DEFAULT = """# Candidate profile
- Strong: Python, TypeScript, Go, AWS, backend/platform, cloud infra, small-team lead
- Not: Java, Rust, C++, React, frontend, QA/test automation, Solidity dev
- Target: Senior/Staff/Principal backend, 6+ years
"""


def load_candidate_profile() -> str:
    if PROFILE_PATH.exists():
        text = PROFILE_PATH.read_text(encoding="utf-8").strip()
        if text:
            return text
    return _DEFAULT.strip()


def save_candidate_profile(content: str) -> None:
    path = candidate_profile_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
