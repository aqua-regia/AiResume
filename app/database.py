"""SQLite persistence for jobs and applications."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "app.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(applications)").fetchall()}
    if "job_link_key" not in cols:
        conn.execute("ALTER TABLE applications ADD COLUMN job_link_key TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_applications_job_link_key "
        "ON applications(job_link_key) WHERE job_link_key IS NOT NULL AND job_link_key != ''"
    )
    dcols = {r[1] for r in conn.execute("PRAGMA table_info(discovered_jobs)").fetchall()}
    if "posted_at" not in dcols:
        conn.execute("ALTER TABLE discovered_jobs ADD COLUMN posted_at TEXT")
    if "source_board" not in dcols:
        conn.execute("ALTER TABLE discovered_jobs ADD COLUMN source_board TEXT")
    if "reaction" not in dcols:
        conn.execute("ALTER TABLE discovered_jobs ADD COLUMN reaction TEXT")
    if "skip_reason" not in dcols:
        conn.execute("ALTER TABLE discovered_jobs ADD COLUMN skip_reason TEXT")


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                job_link_key TEXT,
                company TEXT NOT NULL,
                role_title TEXT NOT NULL,
                job_link TEXT,
                company_email TEXT,
                applied_date TEXT,
                status TEXT DEFAULT 'draft',
                jd_text TEXT,
                jd_path TEXT,
                analysis_json TEXT,
                resume_tex_path TEXT,
                resume_pdf_path TEXT,
                cover_letter_path TEXT,
                user_notes TEXT,
                feedback_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_applications_company ON applications(company);

            CREATE TABLE IF NOT EXISTS discovered_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_link_key TEXT UNIQUE NOT NULL,
                job_link TEXT,
                company TEXT,
                job_title TEXT,
                location TEXT,
                remote_type TEXT,
                job_profile_json TEXT,
                jd_text TEXT,
                match_score INTEGER DEFAULT 0,
                match_label TEXT,
                match_tone TEXT,
                analysis_json TEXT,
                role_fit_json TEXT,
                suited_for_me INTEGER DEFAULT 0,
                keywords_json TEXT,
                must_have_skills_json TEXT,
                languages_json TEXT,
                status TEXT DEFAULT 'discovered',
                posted_at TEXT,
                source_board TEXT,
                reaction TEXT,
                skip_reason TEXT,
                discovered_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_discovered_match_score
                ON discovered_jobs(match_score DESC);
            CREATE INDEX IF NOT EXISTS idx_discovered_company
                ON discovered_jobs(company);

            CREATE TABLE IF NOT EXISTS llm_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                prompt_set TEXT NOT NULL,
                provider TEXT,
                model TEXT,
                source TEXT,
                job_link_key TEXT,
                company TEXT,
                role_title TEXT,
                job_link TEXT,
                input_chars INTEGER DEFAULT 0,
                output_chars INTEGER DEFAULT 0,
                prompt_tokens INTEGER DEFAULT 0,
                completion_tokens INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                ok INTEGER DEFAULT 1,
                error TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_llm_usage_created
                ON llm_usage(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_llm_usage_prompt
                ON llm_usage(prompt_set);
            """
        )
        _migrate(conn)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for key in ("analysis_json", "feedback_json"):
        if d.get(key):
            try:
                d[key] = json.loads(d[key])
            except json.JSONDecodeError:
                pass
    return d


def list_applications(*, include_tracking: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM applications"
    if not include_tracking:
        sql += " WHERE status IS NULL OR status != 'tracking'"
    sql += " ORDER BY updated_at DESC"
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_application(slug: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE slug = ?", (slug,)
        ).fetchone()
    return row_to_dict(row)


def get_application_by_job_link_key(key: str) -> dict[str, Any] | None:
    if not key:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE job_link_key = ?", (key,)
        ).fetchone()
    return row_to_dict(row)


def upsert_application(data: dict[str, Any]) -> dict[str, Any]:
    now = _utc_now()
    job_link_key = data.get("job_link_key") or ""

    existing = None
    if job_link_key:
        existing = get_application_by_job_link_key(job_link_key)
    slug = data["slug"]
    if existing:
        slug = existing["slug"]
    elif not get_application(slug):
        pass
    else:
        ex2 = get_application(slug)
        if ex2 and job_link_key and ex2.get("job_link_key") != job_link_key:
            pass

    analysis = data.get("analysis")
    feedback = data.get("feedback")
    fields = {
        "company": data.get("company", ""),
        "role_title": data.get("role_title", ""),
        "job_link": data.get("job_link"),
        "job_link_key": job_link_key or None,
        "company_email": data.get("company_email"),
        "applied_date": data.get("applied_date"),
        "status": data.get("status", "draft"),
        "jd_text": data.get("jd_text"),
        "jd_path": data.get("jd_path"),
        "analysis_json": json.dumps(analysis) if analysis else None,
        "resume_tex_path": data.get("resume_tex_path"),
        "resume_pdf_path": data.get("resume_pdf_path"),
        "cover_letter_path": data.get("cover_letter_path"),
        "user_notes": data.get("user_notes"),
        "feedback_json": json.dumps(feedback) if feedback else None,
        "updated_at": now,
    }
    with get_conn() as conn:
        if existing:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(
                f"UPDATE applications SET {sets} WHERE slug = ?",
                (*fields.values(), slug),
            )
        else:
            conn.execute(
                """
                INSERT INTO applications (
                    slug, job_link_key, company, role_title, job_link, company_email,
                    applied_date, status, jd_text, jd_path, analysis_json,
                    resume_tex_path, resume_pdf_path, cover_letter_path,
                    user_notes, feedback_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    slug,
                    fields["job_link_key"],
                    fields["company"],
                    fields["role_title"],
                    fields["job_link"],
                    fields["company_email"],
                    fields["applied_date"],
                    fields["status"],
                    fields["jd_text"],
                    fields["jd_path"],
                    fields["analysis_json"],
                    fields["resume_tex_path"],
                    fields["resume_pdf_path"],
                    fields["cover_letter_path"],
                    fields["user_notes"],
                    fields["feedback_json"],
                    now,
                    now,
                ),
            )
    return get_application(slug)  # type: ignore[return-value]


def update_application_fields(slug: str, **kwargs: Any) -> dict[str, Any] | None:
    allowed = {
        "company",
        "role_title",
        "job_link",
        "job_link_key",
        "company_email",
        "applied_date",
        "status",
        "user_notes",
        "resume_tex_path",
        "resume_pdf_path",
        "cover_letter_path",
        "jd_text",
    }
    parts: dict[str, Any] = {k: v for k, v in kwargs.items() if k in allowed and v is not None}
    if "analysis" in kwargs:
        parts["analysis_json"] = json.dumps(kwargs["analysis"])
    if "feedback" in kwargs:
        parts["feedback_json"] = json.dumps(kwargs["feedback"])
    if not parts:
        return get_application(slug)
    parts["updated_at"] = _utc_now()
    sets = ", ".join(f"{k} = ?" for k in parts)
    with get_conn() as conn:
        conn.execute(
            f"UPDATE applications SET {sets} WHERE slug = ?",
            (*parts.values(), slug),
        )
    return get_application(slug)


def _discovered_row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    d["id"] = str(d["id"])
    for key, out_key, default in (
        ("job_profile_json", "job_profile", {}),
        ("analysis_json", "analysis", {}),
        ("role_fit_json", "role_fit", {}),
        ("keywords_json", "keywords_for_resume", []),
        ("must_have_skills_json", "must_have_skills", []),
        ("languages_json", "languages", []),
    ):
        raw = d.pop(key, None)
        if raw:
            try:
                d[out_key] = json.loads(raw)
            except json.JSONDecodeError:
                d[out_key] = raw
        else:
            d[out_key] = default
    d.pop("suited_for_me", None)
    if not d.get("role_fit"):
        d.pop("role_fit", None)
    return d


def discovered_job_has_analysis(row: dict[str, Any] | None) -> bool:
    """True when JD vs resume analysis already exists (skip repeat LLM analyze)."""
    if not row:
        return False
    analysis = row.get("analysis")
    if isinstance(analysis, dict) and (
        analysis.get("fit") or analysis.get("sections") or analysis.get("summary")
    ):
        return True
    if int(row.get("match_score") or 0) > 0 and (row.get("status") or "") == "analyzed":
        return True
    return False


def discovered_job_has_extract(row: dict[str, Any] | None) -> bool:
    """True when full page extract / profile already stored (skip repeat extract_job)."""
    if not row:
        return False
    status = (row.get("status") or "").strip().lower()
    if status in ("fetched", "analyzed", "applied"):
        return True
    jd = (row.get("jd_text") or "").strip()
    profile = row.get("job_profile") if isinstance(row.get("job_profile"), dict) else {}
    if len(jd) >= 200:
        return True
    if len(jd) >= 80 and any(
        profile.get(k)
        for k in (
            "must_have_skills",
            "hard_requirements",
            "responsibilities_specific",
            "languages",
        )
    ):
        return True
    return False


def upsert_discovered_job(doc: dict[str, Any]) -> dict[str, Any]:
    key = doc["job_link_key"]
    now = _utc_now()
    existing = get_discovered_job(key)
    discovered_at = existing["discovered_at"] if existing else now

    incoming_analysis = doc.get("analysis")
    if existing and (incoming_analysis is None or incoming_analysis == {}):
        if discovered_job_has_analysis(existing):
            doc = {
                **doc,
                "analysis": existing.get("analysis") or {},
                "match_score": existing.get("match_score") or 0,
                "match_label": existing.get("match_label") or "",
                "match_tone": existing.get("match_tone") or "ok",
            }
    incoming_jd = (doc.get("jd_text") or "").strip()
    existing_jd = (existing.get("jd_text") or "").strip() if existing else ""
    if existing and len(incoming_jd) < len(existing_jd):
        doc["jd_text"] = existing_jd
    incoming_profile = doc.get("job_profile") if isinstance(doc.get("job_profile"), dict) else {}
    existing_profile = (
        existing.get("job_profile") if isinstance(existing.get("job_profile"), dict) else {}
    )
    if existing and not incoming_profile and existing_profile:
        doc["job_profile"] = existing_profile

    status = doc.get("status", "discovered")
    if existing:
        prev_status = (existing.get("status") or "").strip().lower()
        if prev_status in ("analyzed", "applied", "skipped_llm") and status in (
            "discovered",
            "fetched",
            "analyzing",
        ):
            status = existing.get("status") or status

    fields = {
        "job_link": doc.get("job_link"),
        "company": doc.get("company", ""),
        "job_title": doc.get("job_title", ""),
        "location": doc.get("location", ""),
        "remote_type": doc.get("remote_type", ""),
        "job_profile_json": json.dumps(doc.get("job_profile") or {}),
        "jd_text": doc.get("jd_text"),
        "match_score": int(doc.get("match_score") or 0),
        "match_label": doc.get("match_label", ""),
        "match_tone": doc.get("match_tone", "ok"),
        "analysis_json": json.dumps(doc.get("analysis") or {}),
        "role_fit_json": json.dumps({}),
        "suited_for_me": 0,
        "keywords_json": json.dumps(doc.get("keywords_for_resume") or []),
        "must_have_skills_json": json.dumps(doc.get("must_have_skills") or []),
        "languages_json": json.dumps(doc.get("languages") or []),
        "status": status,
        "posted_at": doc.get("posted_at") or (existing or {}).get("posted_at", ""),
        "source_board": doc.get("source_board")
        or (existing or {}).get("source_board", ""),
        "reaction": doc.get("reaction") or (existing or {}).get("reaction", ""),
        "skip_reason": doc.get("skip_reason") or (existing or {}).get("skip_reason", ""),
        "discovered_at": discovered_at,
        "updated_at": now,
    }
    with get_conn() as conn:
        if existing:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(
                f"UPDATE discovered_jobs SET {sets} WHERE job_link_key = ?",
                (*fields.values(), key),
            )
        else:
            conn.execute(
                """
                INSERT INTO discovered_jobs (
                    job_link_key, job_link, company, job_title, location, remote_type,
                    job_profile_json, jd_text, match_score, match_label, match_tone,
                    analysis_json, role_fit_json, suited_for_me, keywords_json,
                    must_have_skills_json, languages_json, status, posted_at, source_board,
                    reaction, skip_reason, discovered_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    fields["job_link"],
                    fields["company"],
                    fields["job_title"],
                    fields["location"],
                    fields["remote_type"],
                    fields["job_profile_json"],
                    fields["jd_text"],
                    fields["match_score"],
                    fields["match_label"],
                    fields["match_tone"],
                    fields["analysis_json"],
                    fields["role_fit_json"],
                    fields["suited_for_me"],
                    fields["keywords_json"],
                    fields["must_have_skills_json"],
                    fields["languages_json"],
                    fields["status"],
                    fields["posted_at"],
                    fields["source_board"],
                    fields["reaction"],
                    fields["skip_reason"],
                    fields["discovered_at"],
                    fields["updated_at"],
                ),
            )
    return get_discovered_job(key)  # type: ignore[return-value]


_DISCOVER_BUCKETS = frozenset(
    {"new", "liked", "applied", "disliked", "gate_skipped", "all"}
)


def _discover_bucket_clause(bucket: str) -> str | None:
    b = (bucket or "new").strip().lower()
    if b == "new":
        return (
            "(reaction IS NULL OR reaction = '') "
            "AND (status IS NULL OR status NOT IN ('skipped_llm'))"
        )
    if b == "liked":
        return "reaction = 'liked'"
    if b == "applied":
        return "reaction = 'applied'"
    if b == "disliked":
        return "reaction = 'disliked'"
    if b == "gate_skipped":
        return (
            "status = 'skipped_llm' "
            "AND (reaction IS NULL OR reaction = '')"
        )
    if b == "all":
        return None
    return "(reaction IS NULL OR reaction = '')"


def list_discovered_jobs(
    *,
    min_score: int | None = None,
    bucket: str = "new",
    include_disliked: bool = False,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    b = (bucket or "new").strip().lower()
    if b not in _DISCOVER_BUCKETS:
        b = "new"
    if include_disliked and b == "new":
        b = "all"
    clause = _discover_bucket_clause(b)
    if clause:
        clauses.append(clause)
    if min_score is not None and b != "gate_skipped":
        clauses.append("match_score >= ?")
        params.append(min_score)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order = (
        "updated_at DESC"
        if b == "gate_skipped"
        else "match_score DESC, updated_at DESC"
    )
    sql = f"SELECT * FROM discovered_jobs {where} ORDER BY {order} LIMIT ?"
    params.append(max(limit * 5, limit))
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = [_discovered_row_to_dict(r) for r in rows]  # type: ignore[misc]
    if b == "gate_skipped":
        return out[:limit]
    from app.services.job_recency import posted_at_is_recent

    return [r for r in out if posted_at_is_recent(r.get("posted_at", ""))][:limit]


def discover_bucket_counts(*, min_score: int | None = None) -> dict[str, int]:
    """Recent-job counts per Discover bucket (for tab badges)."""
    counts: dict[str, int] = {}
    for name in ("new", "liked", "applied", "disliked", "gate_skipped"):
        counts[name] = len(
            list_discovered_jobs(min_score=min_score, bucket=name, limit=10_000)
        )
    return counts


def list_discovered_jobs_for_analysis(limit: int = 10) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM discovered_jobs
            WHERE (reaction IS NULL OR reaction NOT IN ('disliked', 'applied'))
              AND (analysis_json IS NULL OR analysis_json = '' OR analysis_json = '{}')
              AND status NOT IN ('analyzing', 'analysis_failed', 'skipped_llm', 'analyzed')
              AND (match_score IS NULL OR match_score = 0)
            ORDER BY
              CASE WHEN reaction = 'liked' THEN 0 ELSE 1 END,
              updated_at ASC
            LIMIT ?
            """,
            (max(limit * 5, limit),),
        ).fetchall()
    out = [_discovered_row_to_dict(r) for r in rows]  # type: ignore[misc]
    from app.services.job_recency import posted_at_is_recent

    return [r for r in out if posted_at_is_recent(r.get("posted_at", ""))][:limit]


def get_discovered_job(job_link_key: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM discovered_jobs WHERE job_link_key = ?",
            (job_link_key,),
        ).fetchone()
    return _discovered_row_to_dict(row)


def get_all_discovered_job_keys() -> set[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT job_link_key FROM discovered_jobs").fetchall()
    return {r[0] for r in rows if r[0]}


def discovered_job_exists(job_link_key: str) -> bool:
    return get_discovered_job(job_link_key) is not None


def discovered_job_has_score(job_link_key: str) -> bool:
    """True if job was already scored (skip on re-crawl when CRAWL_SKIP_EXISTING=1)."""
    return discovered_job_has_analysis(get_discovered_job(job_link_key))


def update_discovered_status(job_link_key: str, status: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE discovered_jobs SET status = ?, updated_at = ? WHERE job_link_key = ?",
            (status, _utc_now(), job_link_key),
        )


def update_discovered_reaction(job_link_key: str, reaction: str) -> dict[str, Any] | None:
    if reaction not in ("liked", "disliked", "applied", ""):
        raise ValueError("reaction must be liked, disliked, applied, or empty")
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE discovered_jobs SET reaction = ?, updated_at = ? WHERE job_link_key = ?",
            (reaction, _utc_now(), job_link_key),
        )
        if cur.rowcount == 0:
            return None
    return get_discovered_job(job_link_key)


def insert_llm_usage(row: dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO llm_usage (
                created_at, prompt_set, provider, model, source,
                job_link_key, company, role_title, job_link,
                input_chars, output_chars, prompt_tokens, completion_tokens,
                total_tokens, ok, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _utc_now(),
                row.get("prompt_set", ""),
                row.get("provider", ""),
                row.get("model", ""),
                row.get("source", ""),
                row.get("job_link_key", ""),
                row.get("company", ""),
                row.get("role_title", ""),
                row.get("job_link", ""),
                int(row.get("input_chars") or 0),
                int(row.get("output_chars") or 0),
                int(row.get("prompt_tokens") or 0),
                int(row.get("completion_tokens") or 0),
                int(row.get("total_tokens") or 0),
                1 if row.get("ok", True) else 0,
                row.get("error") or "",
            ),
        )


def query_llm_usage_summary() -> dict[str, Any]:
    """Compact totals for the global token/cost floater (today = display TZ, default IST)."""
    from app.services.app_timezone import (
        SQLITE_IST_DAY_FROM_CREATED,
        SQLITE_IST_TODAY,
        display_today_str,
        display_timezone_name,
    )

    with get_conn() as conn:
        all_row = conn.execute(
            """
            SELECT
                COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COUNT(*) AS calls
            FROM llm_usage
            WHERE ok = 1
            """
        ).fetchone()
        today_row = conn.execute(
            f"""
            SELECT
                COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COUNT(*) AS calls
            FROM llm_usage
            WHERE ok = 1 AND {SQLITE_IST_DAY_FROM_CREATED} = {SQLITE_IST_TODAY}
            """
        ).fetchone()
    return {
        "day": display_today_str(),
        "timezone": display_timezone_name(),
        "all_time": dict(all_row) if all_row else {},
        "today": dict(today_row) if today_row else {},
    }


def query_llm_metrics() -> dict[str, Any]:
    """Aggregates for the Metrics dashboard."""
    with get_conn() as conn:
        totals_row = conn.execute(
            """
            SELECT
                COUNT(*) AS calls,
                SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END) AS ok_calls,
                SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failed_calls,
                COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COALESCE(SUM(input_chars), 0) AS input_chars,
                COALESCE(SUM(output_chars), 0) AS output_chars
            FROM llm_usage
            """
        ).fetchone()

        by_prompt = [
            dict(r)
            for r in conn.execute(
                """
                SELECT prompt_set,
                       COUNT(*) AS calls,
                       SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END) AS ok_calls,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM llm_usage
                GROUP BY prompt_set
                ORDER BY total_tokens DESC
                """
            ).fetchall()
        ]

        by_source = [
            dict(r)
            for r in conn.execute(
                """
                SELECT COALESCE(NULLIF(source, ''), '(unknown)') AS source,
                       COUNT(*) AS calls,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM llm_usage
                GROUP BY source
                ORDER BY total_tokens DESC
                """
            ).fetchall()
        ]

        from app.services.app_timezone import SQLITE_IST_DAY_FROM_CREATED

        by_day = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT {SQLITE_IST_DAY_FROM_CREATED} AS day,
                       COUNT(*) AS calls,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens
                FROM llm_usage
                WHERE created_at >= datetime('now', '-30 days')
                GROUP BY day
                ORDER BY day ASC
                """
            ).fetchall()
        ]

        by_job = [
            dict(r)
            for r in conn.execute(
                """
                SELECT job_link_key, company, role_title,
                       COUNT(*) AS calls,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM llm_usage
                WHERE job_link_key IS NOT NULL AND job_link_key != ''
                GROUP BY job_link_key
                ORDER BY total_tokens DESC
                LIMIT 25
                """
            ).fetchall()
        ]

        recent = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, created_at, prompt_set, provider, model, source,
                       job_link_key, company, role_title, job_link,
                       input_chars, output_chars, prompt_tokens, completion_tokens,
                       total_tokens, ok, error
                FROM llm_usage
                ORDER BY id DESC
                LIMIT 80
                """
            ).fetchall()
        ]

    totals = dict(totals_row) if totals_row else {}
    return {
        "totals": totals,
        "by_prompt_set": by_prompt,
        "by_source": by_source,
        "by_day": by_day,
        "by_job": by_job,
        "recent": recent,
    }


_DISCOVERED_HAS_ANALYSIS = (
    "analysis_json IS NOT NULL "
    "AND TRIM(analysis_json) != '' "
    "AND TRIM(analysis_json) != '{}'"
)


def _board_metrics_group_expr(column: str = "source_board") -> str:
    """Collapse crawl URL seeds (e.g. ``Board · Engineering``) into one board row."""
    trimmed = f"COALESCE(NULLIF(TRIM({column}), ''), '(unknown)')"
    sep = " · "
    return (
        f"CASE WHEN INSTR({trimmed}, '{sep}') > 0 "
        f"THEN TRIM(SUBSTR({trimmed}, 1, INSTR({trimmed}, '{sep}') - 1)) "
        f"ELSE {trimmed} END"
    )


def query_discovered_jobs_by_board() -> dict[str, Any]:
    """Per crawl board: detected jobs and pipeline counts for the Metrics tab."""
    board_expr = _board_metrics_group_expr("source_board")
    counts_sql = f"""
        COUNT(*) AS total,
        SUM(CASE WHEN reaction = 'liked' THEN 1 ELSE 0 END) AS liked,
        SUM(CASE WHEN reaction = 'applied' THEN 1 ELSE 0 END) AS applied,
        SUM(CASE WHEN reaction = 'disliked' THEN 1 ELSE 0 END) AS disliked,
        SUM(CASE WHEN status = 'skipped_llm' THEN 1 ELSE 0 END) AS not_scanned,
        SUM(CASE WHEN {_DISCOVERED_HAS_ANALYSIS} THEN 1 ELSE 0 END) AS analyzed,
        SUM(CASE WHEN status = 'analyzing' THEN 1 ELSE 0 END) AS analyzing,
        SUM(CASE WHEN status = 'analysis_failed' THEN 1 ELSE 0 END) AS analysis_failed,
        SUM(
            CASE
                WHEN (reaction IS NULL OR reaction = '')
                 AND (status IS NULL OR status NOT IN ('skipped_llm'))
                 AND NOT ({_DISCOVERED_HAS_ANALYSIS})
                THEN 1 ELSE 0
            END
        ) AS pending,
        SUM(CASE WHEN reaction = 'disliked' THEN 1 ELSE 0 END) AS stack_disliked,
        SUM(CASE WHEN reaction = 'applied' THEN 1 ELSE 0 END) AS stack_applied,
        SUM(CASE WHEN reaction = 'liked' THEN 1 ELSE 0 END) AS stack_liked,
        SUM(
            CASE
                WHEN (reaction IS NULL OR reaction = '')
                 AND status = 'skipped_llm'
                THEN 1 ELSE 0
            END
        ) AS stack_not_scanned,
        SUM(
            CASE
                WHEN (reaction IS NULL OR reaction = '')
                 AND (status IS NULL OR status NOT IN ('skipped_llm'))
                 AND ({_DISCOVERED_HAS_ANALYSIS})
                THEN 1 ELSE 0
            END
        ) AS stack_analyzed,
        SUM(
            CASE
                WHEN (reaction IS NULL OR reaction = '')
                 AND (status IS NULL OR status NOT IN ('skipped_llm', 'analyzing'))
                 AND NOT ({_DISCOVERED_HAS_ANALYSIS})
                THEN 1 ELSE 0
            END
        ) AS stack_pending
    """
    with get_conn() as conn:
        totals_row = conn.execute(
            f"SELECT {counts_sql} FROM discovered_jobs"
        ).fetchone()
        by_board = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT {board_expr} AS board,
                       {counts_sql}
                FROM discovered_jobs
                GROUP BY board
                ORDER BY total DESC, board ASC
                """
            ).fetchall()
        ]
    return {
        "totals": dict(totals_row) if totals_row else {},
        "by_board": by_board,
    }


def clear_all_data() -> dict[str, int]:
    """Remove all applications, discovered jobs, and LLM usage metrics."""
    with get_conn() as conn:
        d1 = conn.execute("SELECT COUNT(*) FROM discovered_jobs").fetchone()[0]
        d2 = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        d3 = conn.execute("SELECT COUNT(*) FROM llm_usage").fetchone()[0]
        conn.execute("DELETE FROM discovered_jobs")
        conn.execute("DELETE FROM applications")
        conn.execute("DELETE FROM llm_usage")
    return {
        "discovered_jobs": int(d1),
        "applications": int(d2),
        "llm_usage": int(d3),
    }
