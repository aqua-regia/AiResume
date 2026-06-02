"""Shipped defaults for prompts and context — restored via Reset in the UI."""

from __future__ import annotations

import shutil
from pathlib import Path

from app.services.prompt_loader import PROMPT_SETS
from app.services.user_config import CONTEXT_FILES, prompts_dir, safe_context_path

ROOT = Path(__file__).resolve().parents[2]
DEFAULTS_DIR = ROOT / "defaults"
DEFAULTS_PROMPTS = DEFAULTS_DIR / "prompts"
DEFAULTS_CONTEXT = DEFAULTS_DIR / "context"


def _default_prompt_path(name: str, part: str) -> Path:
    if name not in PROMPT_SETS:
        raise KeyError(name)
    sys_file, user_file = PROMPT_SETS[name]
    if part == "system":
        return DEFAULTS_PROMPTS / sys_file
    if part == "user":
        return DEFAULTS_PROMPTS / user_file
    if part == "extra":
        return DEFAULTS_PROMPTS / f"{name}.extra.txt"
    raise ValueError("part must be system, user, or extra")


def _live_prompt_path(name: str, part: str) -> Path:
    if name not in PROMPT_SETS:
        raise KeyError(name)
    sys_file, user_file = PROMPT_SETS[name]
    live = prompts_dir()
    if part == "system":
        return live / sys_file
    if part == "user":
        return live / user_file
    if part == "extra":
        return live / f"{name}.extra.txt"
    raise ValueError("part must be system, user, or extra")


def read_default_prompt_part(name: str, part: str) -> str:
    src = _default_prompt_path(name, part)
    if not src.exists():
        if part == "extra":
            return ""
        raise FileNotFoundError(f"Default missing: {src.relative_to(ROOT)}")
    return src.read_text(encoding="utf-8")


def reset_prompt_part_to_default(name: str, part: str) -> str:
    """Copy shipped default into live config/prompts and return content."""
    src = _default_prompt_path(name, part)
    dest = _live_prompt_path(name, part)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        if part == "extra":
            dest.write_text("", encoding="utf-8")
            return ""
        raise FileNotFoundError(f"Default missing: {src.relative_to(ROOT)}")
    shutil.copy2(src, dest)
    return dest.read_text(encoding="utf-8")


def read_default_context(filename: str) -> str:
    if filename not in CONTEXT_FILES:
        raise ValueError("invalid context file")
    src = DEFAULTS_CONTEXT / filename
    if not src.exists():
        raise FileNotFoundError(f"Default missing: {src.relative_to(ROOT)}")
    return src.read_text(encoding="utf-8")


def reset_context_to_default(filename: str) -> str:
    if filename not in CONTEXT_FILES:
        raise ValueError("invalid context file")
    src = DEFAULTS_CONTEXT / filename
    dest = safe_context_path(filename)
    if not src.exists():
        raise FileNotFoundError(f"Default missing: {src.relative_to(ROOT)}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return dest.read_text(encoding="utf-8")
