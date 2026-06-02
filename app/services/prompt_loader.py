"""Load LLM prompts from config/prompts/ — editable without code changes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.services.user_config import prompts_dir

ROOT = Path(__file__).resolve().parents[2]


PROMPTS_DIR = prompts_dir()

# Maps task name -> (system file, user file)
PROMPT_SETS: dict[str, tuple[str, str]] = {
    "extract_job": ("extract_job.system.txt", "extract_job.user.txt"),
    "analyze_jd": ("analyze_jd.system.txt", "analyze_jd.user.txt"),
    "parse_feedback": ("parse_feedback.system.txt", "parse_feedback.user.txt"),
    "refine_slug": ("refine_slug.system.txt", "refine_slug.user.txt"),
    "base_resume_rewrite": (
        "base_resume_rewrite.system.txt",
        "base_resume_rewrite.user.txt",
    ),
    "infer_role_years": ("infer_role_years.system.txt", "infer_role_years.user.txt"),
    "score_match": ("score_match.system.txt", "score_match.user.txt"),
}

_PREVIEW_HTML = 12_000


def list_prompt_sets() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, (sys_f, user_f) in PROMPT_SETS.items():
        extra = PROMPTS_DIR / f"{name}.extra.txt"
        out.append(
            {
                "name": name,
                "system_file": sys_f,
                "user_file": user_f,
                "extra_file": f"{name}.extra.txt" if extra.exists() else None,
                "has_extra": extra.exists(),
            }
        )
    return out


def _read_part(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Prompt file missing: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8").strip()


def _load_extra(name: str) -> str:
    path = PROMPTS_DIR / f"{name}.extra.txt"
    if not path.exists():
        return ""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#"):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _substitute(template: str, variables: dict[str, str]) -> str:
    out = template
    for key, value in variables.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def build_prompt(name: str, **variables: str) -> tuple[str, str]:
    """Return (system, user) messages for the given prompt set."""
    if name not in PROMPT_SETS:
        raise KeyError(f"Unknown prompt set: {name}")
    sys_file, user_file = PROMPT_SETS[name]
    system = _read_part(PROMPTS_DIR / sys_file)
    extra = _load_extra(name)
    if extra:
        system = f"{system}\n\n{extra}"
    user = _substitute(_read_part(PROMPTS_DIR / user_file), variables)
    return system, user


def preview_prompt(
    name: str,
    *,
    truncate_html: int = _PREVIEW_HTML,
    **variables: str,
) -> dict[str, Any]:
    """Build prompt plus metadata for UI / debug."""
    vars_copy = dict(variables)
    html_full_len = len(vars_copy.get("html", "") or "")
    if "html" in vars_copy and truncate_html and html_full_len > truncate_html:
        vars_copy["html"] = (
            vars_copy["html"][:truncate_html]
            + f"\n\n[... HTML truncated for preview; full length {html_full_len} chars ...]"
        )
    system, user = build_prompt(name, **vars_copy)
    return {
        "name": name,
        "system": system,
        "user": user,
        "model_note": "Sent to API as messages: [{role: system, content: system}, {role: user, content: user}]",
        "html_full_chars": html_full_len if "html" in variables else None,
        "variables": {k: (len(v) if k in ("html", "jd", "resume") else v) for k, v in variables.items()},
    }


def get_prompt_files(name: str) -> dict[str, str]:
    if name not in PROMPT_SETS:
        raise KeyError(name)
    sys_file, user_file = PROMPT_SETS[name]
    extra_path = PROMPTS_DIR / f"{name}.extra.txt"
    return {
        "name": name,
        "system": _read_part(PROMPTS_DIR / sys_file),
        "user": _read_part(PROMPTS_DIR / user_file),
        "extra": extra_path.read_text(encoding="utf-8") if extra_path.exists() else "",
    }


def save_prompt_part(name: str, part: str, content: str) -> None:
    if name not in PROMPT_SETS:
        raise KeyError(name)
    sys_file, user_file = PROMPT_SETS[name]
    if part == "system":
        path = PROMPTS_DIR / sys_file
    elif part == "user":
        path = PROMPTS_DIR / user_file
    elif part == "extra":
        path = PROMPTS_DIR / f"{name}.extra.txt"
        if not path.exists():
            path.write_text("# Optional rules appended to system prompt.\n\n", encoding="utf-8")
    else:
        raise ValueError("part must be system, user, or extra")
    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
