"""Very short resume filenames: resume_{co}_{role}_{id}."""

from __future__ import annotations

import hashlib
import re

MAX_SLUG_LEN = 24

_ROLE_ABBREV: dict[str, str] = {
    "senior": "sr",
    "staff": "st",
    "principal": "pr",
    "lead": "ld",
    "junior": "jr",
    "associate": "asc",
    "software": "",
    "engineer": "eng",
    "engineering": "eng",
    "developer": "dev",
    "development": "dev",
    "backend": "be",
    "back": "be",
    "frontend": "fe",
    "front": "fe",
    "fullstack": "fs",
    "full": "fs",
    "stack": "fs",
    "infrastructure": "infra",
    "infra": "infra",
    "platform": "plat",
    "distributed": "dist",
    "systems": "sys",
    "system": "sys",
    "machine": "ml",
    "learning": "ml",
    "scientist": "sci",
    "architect": "arch",
    "manager": "mgr",
    "director": "dir",
    "devops": "ops",
    "security": "sec",
    "mobile": "mob",
    "android": "and",
    "ios": "ios",
    "data": "data",
    "analytics": "an",
    "applied": "app",
    "research": "res",
}

_ROLE_STOP = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "at",
        "in",
        "for",
        "to",
        "with",
        "ii",
        "iii",
        "iv",
        "i",
        "job",
        "role",
        "position",
        "remote",
        "hybrid",
        "onsite",
    }
)

_COMPANY_TRIM = re.compile(
    r"\b(inc|llc|ltd|corp|corporation|company|co|group|technologies|technology|tech)\b",
    re.I,
)


def short_company(company: str) -> str:
    c = _COMPANY_TRIM.sub("", company)
    c = re.sub(r"[^a-zA-Z0-9]+", "", c).lower()
    if len(c) > 8:
        c = c[:8]
    return c or "co"


def abbreviate_role(role: str) -> str:
    words = re.findall(r"[a-zA-Z0-9]+", role.lower())
    parts: list[str] = []
    seen: set[str] = set()
    for w in words:
        if w in _ROLE_STOP or w in seen:
            continue
        seen.add(w)
        if w in _ROLE_ABBREV:
            ab = _ROLE_ABBREV[w]
            if ab:
                parts.append(ab)
        elif len(w) <= 5 and w not in _ROLE_ABBREV.values():
            parts.append(w[:5])
    if not parts:
        parts = [re.sub(r"[^a-z0-9]+", "", role.lower())[:6] or "role"]
    return "_".join(parts[:3])


def link_id(link_key: str = "", url: str = "") -> str:
    if link_key:
        digest = hashlib.sha256(link_key.encode()).hexdigest()
        return digest[:4]
    if url:
        return hashlib.sha256(url.encode()).hexdigest()[:4]
    return ""


def short_slug(company: str, role: str, link_key: str = "", url: str = "") -> str:
    co = short_company(company)
    ro = abbreviate_role(role)
    lid = link_id(link_key, url)
    base = f"resume_{co}_{ro}"
    if lid:
        base = f"{base}_{lid}"
    base = re.sub(r"_+", "_", base).strip("_").lower()
    if len(base) <= MAX_SLUG_LEN:
        return base
    # Trim role tokens first, then company
    without_prefix = base[7:]  # drop resume_
    parts = without_prefix.split("_")
    if len(parts) >= 2 and lid and parts[-1] == lid:
        id_part = parts[-1]
        body = parts[:-1]
    else:
        id_part = ""
        body = parts
    while len(f"resume_{'_'.join(body)}_{id_part}".rstrip("_")) > MAX_SLUG_LEN and len(
        body
    ) > 1:
        body.pop()
    out = f"resume_{'_'.join(body)}"
    if id_part:
        out = f"{out}_{id_part}"
    return out[:MAX_SLUG_LEN].rstrip("_")
