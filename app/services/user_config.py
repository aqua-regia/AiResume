"""Paths for all user-editable config, context, and prompt files (under config/)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Single directory for human-edited inputs (see config/README.md)
USER_INPUT_DIR = ROOT / "config"

MATCH_CRITERIA_PATH = USER_INPUT_DIR / "match_criteria.json"
CRAWL_SOURCES_PATH = USER_INPUT_DIR / "crawl_sources.json"
CRAWL_URLS_PATH = USER_INPUT_DIR / "crawl_urls.json"

PROMPTS_DIR = USER_INPUT_DIR / "prompts"
EXPERIENCE_JSON_PATH = USER_INPUT_DIR / "experience.json"
CANDIDATE_PROFILE_PATH = USER_INPUT_DIR / "candidate_profile.md"
JOB_CONTEXT_DIR = USER_INPUT_DIR / "job_context"

# Editable markdown/json shown in the Context tab
CONTEXT_FILES = (
    "candidate_profile.md",
    "experience.json",
    "profile.md",
    "cover-letter-notes.md",
    "resume_feedback_notes.md",
)

# Legacy locations (pre-consolidation) — read-only fallback
_LEGACY = {
    "candidate_profile.md": ROOT / "context" / "candidate_profile.md",
    "experience.json": ROOT / "context" / "experience.json",
    "profile.md": ROOT / "context" / "profile.md",
    "cover-letter-notes.md": ROOT / "context" / "cover-letter-notes.md",
    "resume_feedback_notes.md": ROOT / "context" / "resume_feedback_notes.md",
    "prompts": ROOT / "prompts",
    "job_context": ROOT / "context" / "job_context",
}


def resolve_user_file(name: str) -> Path:
    """Resolve a file under config/, with legacy fallback if not migrated yet."""
    primary = USER_INPUT_DIR / name
    if primary.exists():
        return primary
    legacy = _LEGACY.get(name)
    if legacy and legacy.exists():
        return legacy
    return primary


def prompts_dir() -> Path:
    if PROMPTS_DIR.exists():
        return PROMPTS_DIR
    legacy = _LEGACY["prompts"]
    return legacy if legacy.exists() else PROMPTS_DIR


def job_context_dir() -> Path:
    if JOB_CONTEXT_DIR.exists():
        return JOB_CONTEXT_DIR
    legacy = _LEGACY["job_context"]
    return legacy if legacy.exists() else JOB_CONTEXT_DIR


def candidate_profile_path() -> Path:
    return resolve_user_file("candidate_profile.md")


def experience_json_path() -> Path:
    return resolve_user_file("experience.json")


def list_context_filenames() -> list[str]:
    """Filenames for GET/PUT /api/context (includes job_context/*.json)."""
    out: list[str] = []
    for name in CONTEXT_FILES:
        if resolve_user_file(name).exists():
            out.append(name)
    jc = job_context_dir()
    if jc.exists():
        for p in sorted(jc.glob("*.json")):
            out.append(f"job_context/{p.name}")
    return out


def safe_context_path(filename: str) -> Path:
    """Validate API context path and return absolute Path."""
    if ".." in filename:
        raise ValueError("invalid filename")
    if filename.startswith("job_context/"):
        name = filename.split("/", 1)[1]
        if "/" in name or not name.endswith(".json"):
            raise ValueError("invalid filename")
        base = job_context_dir().resolve()
        path = (base / name).resolve()
        if not str(path).startswith(str(base)):
            raise ValueError("invalid path")
        return path
    if "/" in filename:
        raise ValueError("invalid filename")
    base = USER_INPUT_DIR.resolve()
    path = (base / filename).resolve()
    if filename not in CONTEXT_FILES:
        raise ValueError("invalid filename")
    if not str(path).startswith(str(base)):
        raise ValueError("invalid path")
    return path
