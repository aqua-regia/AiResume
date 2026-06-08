"""AiResumeCreator — tailor resumes from JD + context."""

from __future__ import annotations

import asyncio
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.database import (
    clear_all_data,
    discover_bucket_counts,
    discovered_job_has_analysis,
    discovered_job_has_extract,
    get_application,
    get_application_by_job_link_key,
    get_discovered_job,
    init_db,
    list_applications,
    list_discovered_jobs,
    update_application_fields,
    update_discovered_reaction,
    upsert_application,
)
from app.services.crawl_runner import (
    crawl_status,
    request_cancel_crawl,
    request_pause_crawl,
    request_resume_crawl,
    start_crawl,
)
from app.services.discover_analyzer import analysis_status, start_analysis_worker
from app.services.crawl_sources import (
    add_source,
    add_source_url,
    delete_source,
    load_sources as load_crawl_sources,
    list_sources_payload,
    update_source,
    update_source_url,
    update_source_urls,
)
from app.services.board_fetchers import diagnose_board_listings
from app.services.discovered_jobs import (
    mark_discovered_to_apply,
    upsert_discovered_from_payload,
)
from app.services.candidate_profile import load_candidate_profile
from app.services.match_config import export_config_summary
from app.services.feedback_processor import load_job_context, process_feedback
from app.services.jd_analyzer import analyze_jd, load_resume_text
from app.services.prompt_loader import (
    get_prompt_files,
    list_prompt_sets,
    preview_prompt,
    save_prompt_part,
)
from app.services.job_fetcher import fetch_job_from_url
from app.services.job_identity import job_link_key, normalize_job_link, resolve_slug
from app.services.ai_service import ai_unavailable_message, get_ai_service
from app.services.resume_generator import (
    compile_variant,
    generate_latex,
    save_jd,
)

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "app" / "static"
from app.services.user_config import list_context_filenames, safe_context_path

app = FastAPI(title="AiResumeCreator", version="1.0.0")
app.mount(
    "/static",
    StaticFiles(directory=ROOT / "app" / "static"),
    name="static",
)


@app.on_event("startup")
def startup() -> None:
    from app.services.ai_service import _load_env

    _load_env()
    init_db()
    (ROOT / "variants" / "latex").mkdir(parents=True, exist_ok=True)
    (ROOT / "variants" / "pdf").mkdir(parents=True, exist_ok=True)
    (ROOT / "jobs").mkdir(parents=True, exist_ok=True)
    start_analysis_worker()


class FetchJobRequest(BaseModel):
    job_link: str = Field(..., min_length=8)


class AnalyzeRequest(BaseModel):
    company: str = ""
    role_title: str = ""
    job_link: str = ""
    jd_text: str = Field(..., min_length=20)


class GenerateRequest(BaseModel):
    company: str
    role_title: str
    job_link: str = ""
    jd_text: str
    feedback: str = ""
    slug: str | None = None


class ResumePreviewRequest(BaseModel):
    job_link: str = ""
    company: str = ""
    role_title: str = ""
    slug: str | None = None


class ApplyFeedbackRequest(BaseModel):
    company: str
    role_title: str
    job_link: str = Field(..., min_length=8)
    jd_text: str
    feedback: str = Field(..., min_length=10)
    slug: str | None = None


class DiscoverFeedbackRequest(BaseModel):
    feedback: str = Field(..., min_length=3)


class DiscoverReactionRequest(BaseModel):
    reaction: str = Field(..., pattern="^(liked|disliked|applied|)$")


class ApplicationUpdate(BaseModel):
    company_email: str | None = None
    applied_date: str | None = None
    job_link: str | None = None
    status: str | None = None
    user_notes: str | None = None
    feedback: str | None = None


class ContextUpdate(BaseModel):
    filename: str
    content: str


class PromptUpdate(BaseModel):
    part: str = Field(..., pattern="^(system|user|extra)$")
    content: str


class PromptResetRequest(BaseModel):
    part: str = Field(..., pattern="^(system|user|extra)$")


class PromptPreviewRequest(BaseModel):
    name: str = "extract_job"
    url: str = ""
    html: str = ""
    company: str = ""
    role: str = ""
    jd_text: str = ""


class BaseResumeRewriteRequest(BaseModel):
    instructions: str = Field(..., min_length=3)
    current_tex: str | None = None


class BaseResumeSaveRequest(BaseModel):
    content: str = Field(..., min_length=200)
    compile: bool = True


@app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico() -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon")


@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def apple_touch_icon() -> FileResponse:
    return FileResponse(STATIC_DIR / "apple-touch-icon.png", media_type="image/png")


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    from app.services.app_timezone import timezone_api_payload

    return {"status": "ok", **timezone_api_payload()}


@app.get("/api/base-resume")
async def base_resume() -> dict[str, Any]:
    tex = ROOT / "base" / "resume.tex"
    pdf = ROOT / "pdf_resume" / "resume.pdf"
    return {
        "tex_path": str(tex.relative_to(ROOT)) if tex.exists() else None,
        "pdf_path": str(pdf.relative_to(ROOT)) if pdf.exists() else None,
        "pdf_url": "/api/download/base" if pdf.exists() else None,
    }


@app.get("/api/base-resume/tex")
async def base_resume_tex() -> dict[str, Any]:
    tex = ROOT / "base" / "resume.tex"
    if not tex.exists():
        raise HTTPException(404, "base/resume.tex not found")
    return {
        "path": str(tex.relative_to(ROOT)),
        "content": tex.read_text(encoding="utf-8"),
    }


def _validate_resume_latex(content: str) -> None:
    if "\\documentclass" not in content or "\\begin{document}" not in content:
        raise HTTPException(400, "Generated content does not look like full LaTeX")
    if "\\end{document}" not in content:
        raise HTTPException(400, "Generated LaTeX is missing \\end{document}")


def _compile_base_resume() -> tuple[str | None, str]:
    script = ROOT / "scripts" / "compile-resume.sh"
    if not script.exists():
        return None, "compile script missing"
    env = {**os.environ, "OPEN_PDF": "0"}
    try:
        proc = subprocess.run(
            ["bash", str(script), "resume"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        pdf = ROOT / "pdf_resume" / "resume.pdf"
        log = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        if proc.returncode == 0 and pdf.exists():
            return str(pdf.relative_to(ROOT)), log or "OK"
        return None, (log or "compile failed")[-4000:]
    except subprocess.TimeoutExpired:
        return None, "compile timed out"
    except Exception as e:
        return None, str(e)


@app.post("/api/base-resume/rewrite")
async def base_resume_rewrite(req: BaseResumeRewriteRequest) -> dict[str, Any]:
    tex = req.current_tex or (ROOT / "base" / "resume.tex").read_text(encoding="utf-8")
    ai = get_ai_service()
    if not ai.available:
        raise HTTPException(400, ai_unavailable_message())
    try:
        from app.services.llm_usage import usage_meta

        updated = ai.rewrite_base_resume_latex(
            req.instructions,
            tex,
            usage_meta=usage_meta(source="base_resume"),
        )
        _validate_resume_latex(updated)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"DeepSeek resume rewrite failed: {e}") from e
    return {
        "content": updated,
        "provider": ai.provider,
        "model": ai.model,
    }


@app.put("/api/base-resume/tex")
async def base_resume_save(req: BaseResumeSaveRequest) -> dict[str, Any]:
    _validate_resume_latex(req.content)
    tex = ROOT / "base" / "resume.tex"
    tex.parent.mkdir(parents=True, exist_ok=True)
    if tex.exists():
        backup = tex.with_suffix(
            f".{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak.tex"
        )
        backup.write_text(tex.read_text(encoding="utf-8"), encoding="utf-8")
    tex.write_text(req.content, encoding="utf-8")

    # Keep the legacy editable copy in sync if it exists.
    legacy = ROOT / "latex_resume" / "resume.tex"
    if legacy.exists():
        legacy.write_text(req.content, encoding="utf-8")

    pdf_path = None
    compile_log = ""
    if req.compile:
        pdf_path, compile_log = _compile_base_resume()
    return {
        "ok": True,
        "tex_path": str(tex.relative_to(ROOT)),
        "pdf_path": pdf_path,
        "pdf_url": "/api/download/base" if pdf_path else None,
        "compile_log": compile_log,
    }


@app.get("/api/download/base")
async def download_base_pdf() -> FileResponse:
    pdf = ROOT / "pdf_resume" / "resume.pdf"
    if not pdf.exists():
        raise HTTPException(404, "Compile base resume first: ./scripts/compile-resume.sh resume")
    return FileResponse(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
    )


@app.get("/api/download/variant/{slug}")
async def download_variant_pdf(slug: str) -> FileResponse:
    pdf = ROOT / "variants" / "pdf" / f"{slug}.pdf"
    if not pdf.exists():
        raise HTTPException(404, "PDF not found — generate and compile first")
    safe_name = f"{slug}.pdf"
    return FileResponse(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@app.post("/api/resume/preview")
async def resume_preview(req: ResumePreviewRequest) -> dict[str, Any]:
    """Return current job-specific PDF if generated, otherwise base PDF. Read-only."""
    base_pdf = ROOT / "pdf_resume" / "resume.pdf"
    base_url = "/api/download/base" if base_pdf.exists() else None

    app_row = None
    if req.job_link.strip():
        key = job_link_key(req.job_link)
        app_row = get_application_by_job_link_key(key)

    slug = req.slug or (app_row or {}).get("slug")
    if not slug and (req.company.strip() or req.role_title.strip()):
        slug, _ = resolve_slug(
            req.job_link,
            req.company,
            req.role_title,
            use_ai=False,
        )

    if slug:
        pdf = ROOT / "variants" / "pdf" / f"{slug}.pdf"
        if pdf.exists():
            stamp = (app_row or {}).get("updated_at", "")
            suffix = f"?t={stamp}" if stamp else ""
            return {
                "kind": "job",
                "slug": slug,
                "pdf_url": f"/api/download/variant/{slug}{suffix}",
                "fallback": False,
            }

    if base_url:
        return {
            "kind": "base",
            "slug": None,
            "pdf_url": base_url,
            "fallback": True,
        }
    raise HTTPException(404, "No generated resume PDF found")


@app.get("/api/context")
async def list_context() -> dict[str, Any]:
    return {
        "files": list_context_filenames(),
        "dir": "config/",
    }


@app.get("/api/context/{filename}")
async def get_context(filename: str) -> dict[str, str]:
    try:
        path = safe_context_path(filename)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"filename": filename, "content": path.read_text(encoding="utf-8")}


@app.put("/api/context/{filename}")
async def put_context(filename: str, body: ContextUpdate) -> dict[str, str]:
    try:
        path = safe_context_path(filename)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.content, encoding="utf-8")
    return {"ok": True, "filename": filename}


@app.post("/api/context/{filename}/reset")
async def api_reset_context(filename: str) -> dict[str, Any]:
    from app.services.config_defaults import reset_context_to_default

    try:
        content = reset_context_to_default(filename)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, "filename": filename, "content": content}


@app.get("/api/user-config")
async def api_user_config_index() -> dict[str, Any]:
    """Index of editable files under config/."""
    from app.services.user_config import (
        CONTEXT_FILES,
        CRAWL_SOURCES_PATH,
        CRAWL_URLS_PATH,
        MATCH_CRITERIA_PATH,
        PROMPTS_DIR,
    )

    return {
        "dir": "config/",
        "readme": "config/README.md",
        "files": {
            "match_criteria": str(MATCH_CRITERIA_PATH.relative_to(ROOT)),
            "crawl_sources": str(CRAWL_SOURCES_PATH.relative_to(ROOT)),
            "crawl_urls": str(CRAWL_URLS_PATH.relative_to(ROOT)),
            "context": list(CONTEXT_FILES),
            "prompts_dir": str(PROMPTS_DIR.relative_to(ROOT)),
        },
    }


@app.get("/api/prompts")
async def api_list_prompts() -> dict[str, Any]:
    from app.services.user_config import prompts_dir

    return {"prompts": list_prompt_sets(), "dir": str(prompts_dir().relative_to(ROOT)) + "/"}


@app.get("/api/prompts/{name}")
async def api_get_prompt(name: str) -> dict[str, str]:
    try:
        return get_prompt_files(name)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


@app.put("/api/prompts/{name}")
async def api_put_prompt(name: str, body: PromptUpdate) -> dict[str, str]:
    try:
        save_prompt_part(name, body.part, body.content)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "name": name, "part": body.part}


@app.post("/api/prompts/{name}/reset")
async def api_reset_prompt(name: str, body: PromptResetRequest) -> dict[str, Any]:
    from app.services.config_defaults import reset_prompt_part_to_default

    try:
        content = reset_prompt_part_to_default(name, body.part)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, "name": name, "part": body.part, "content": content}


@app.post("/api/prompts/preview")
async def api_preview_prompt(body: PromptPreviewRequest) -> dict[str, Any]:
    from app.services.html_metadata import extract_page_metadata

    try:
        if body.name == "extract_job":
            meta = extract_page_metadata(body.html) if body.html else "(none)"
            return preview_prompt(
                "extract_job",
                url=body.url or "(no url)",
                html=body.html,
                html_metadata=meta,
            )
        if body.name == "analyze_jd":
            resume = ""
            try:
                resume = load_resume_text()
            except FileNotFoundError:
                resume = "(resume.tex not found)"
            from app.services.candidate_profile import load_candidate_profile

            return preview_prompt(
                "analyze_jd",
                company=body.company or "(unknown)",
                role=body.role or "(unknown)",
                jd=body.jd_text or "(empty jd)",
                resume=resume,
                candidate_profile=load_candidate_profile(),
                truncate_html=0,
            )
        return preview_prompt(body.name, url=body.url, company=body.company, role=body.role)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


def _resolve_slug_and_key(
    job_link: str, company: str, role: str, slug_hint: str | None = None
) -> tuple[str, str]:
    if job_link.strip():
        slug, key = resolve_slug(job_link, company, role)
        existing = get_application_by_job_link_key(key)
        if existing:
            return existing["slug"], key
        return slug, key
    if slug_hint:
        return slug_hint, ""
    from app.services.resume_generator import slugify

    return slugify(company, role), ""


@app.get("/api/metrics/usage")
async def llm_usage_metrics() -> dict[str, Any]:
    """Token usage aggregates and recent LLM calls."""
    from app.services.llm_usage import metrics_dashboard

    return metrics_dashboard()


@app.get("/api/metrics/summary")
async def llm_usage_summary() -> dict[str, Any]:
    """Lightweight today + all-time tokens and estimated USD (global floater)."""
    from app.services.llm_usage import usage_summary

    return usage_summary()


@app.post("/api/fetch-job")
async def fetch_job(req: FetchJobRequest) -> dict[str, Any]:
    """Download job page HTML and extract fields via DeepSeek."""
    from app.services.llm_usage import usage_meta

    _, prefetch_key = resolve_slug(req.job_link, "", "")
    try:
        result = await asyncio.to_thread(
            fetch_job_from_url,
            req.job_link,
            usage_meta=usage_meta(
                source="apply_fetch",
                job_link_key=prefetch_key,
                job_link=req.job_link,
            ),
            skip_title_gate=True,
        )
    except Exception as e:
        raise HTTPException(502, f"Job fetch failed: {e}") from e
    slug, key = resolve_slug(
        req.job_link,
        result.get("company", ""),
        result.get("role_title", ""),
    )
    result["slug"] = slug
    result["job_link_key"] = key
    result["job_link_normalized"] = normalize_job_link(req.job_link)
    try:
        upsert_discovered_from_payload(
            job_link=result["job_link_normalized"],
            company=result.get("company", ""),
            title=result.get("role_title", ""),
            jd_text=result.get("jd_text", ""),
            job_profile=result.get("job_profile"),
            status="fetched",
        )
        marked = mark_discovered_to_apply(key)
        if marked:
            result["saved_to_to_apply"] = marked.get("reaction") == "liked"
    except Exception:
        pass
    return result


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    slug, link_key = _resolve_slug_and_key(
        req.job_link, req.company, req.role_title
    )
    existing_app = get_application_by_job_link_key(link_key) or get_application(slug)
    if existing_app and existing_app.get("analysis_json"):
        analysis = existing_app["analysis_json"]
        if isinstance(analysis, dict) and analysis.get("fit"):
            return {
                "slug": slug,
                "job_link_key": link_key,
                "analysis": analysis,
                "application": existing_app,
                "cached": True,
                "saved_to_to_apply": False,
            }
    discover_row = get_discovered_job(link_key)
    if discover_row and discovered_job_has_analysis(discover_row):
        analysis = discover_row.get("analysis") or {}
        app_row = existing_app or upsert_application(
            {
                "slug": slug,
                "job_link_key": link_key,
                "company": req.company,
                "role_title": req.role_title,
                "job_link": normalize_job_link(req.job_link) if req.job_link else req.job_link,
                "jd_text": req.jd_text,
                "analysis": analysis,
                "status": "analyzed",
            }
        )
        return {
            "slug": slug,
            "job_link_key": link_key,
            "analysis": analysis,
            "application": app_row,
            "cached": True,
            "saved_to_to_apply": False,
        }

    from app.services.llm_usage import usage_meta

    try:
        analysis = analyze_jd(
            req.jd_text,
            req.company,
            req.role_title,
            slug=slug,
            usage_meta=usage_meta(
                source="apply_analyze",
                job_link_key=link_key,
                company=req.company,
                role_title=req.role_title,
                job_link=req.job_link or "",
            ),
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        raise HTTPException(
            502, f"DeepSeek analysis failed: {e}"
        ) from e
    jd_path = save_jd(slug, req.jd_text, req.company, req.role_title)
    app_row = upsert_application(
        {
            "slug": slug,
            "job_link_key": link_key,
            "company": req.company,
            "role_title": req.role_title,
            "job_link": normalize_job_link(req.job_link) if req.job_link else req.job_link,
            "jd_text": req.jd_text,
            "jd_path": str(jd_path.relative_to(ROOT)),
            "analysis": analysis,
            "status": "analyzed",
        }
    )
    saved_to_to_apply = False
    if req.job_link:
        try:
            from app.services.jd_schema import normalize_job_profile

            upsert_discovered_from_payload(
                job_link=req.job_link,
                company=req.company,
                title=req.role_title,
                jd_text=req.jd_text,
                job_profile=normalize_job_profile(
                    {"company": req.company, "job_title": req.role_title, "jd_text": req.jd_text}
                ),
                analysis=analysis,
                status="analyzed",
            )
            marked = mark_discovered_to_apply(link_key)
            saved_to_to_apply = bool(marked and marked.get("reaction") == "liked")
        except Exception:
            pass
    from app.services.ai_service import get_ai_service

    ai = get_ai_service()
    prompt_preview = None
    if ai.available:
        try:
            prompt_preview = ai.preview_analyze_jd(
                req.jd_text, req.company, req.role_title, load_resume_text()
            )
            prompt_preview["provider"] = ai.provider
            prompt_preview["model"] = ai.model
        except FileNotFoundError:
            pass

    return {
        "slug": slug,
        "job_link_key": link_key,
        "analysis": analysis,
        "application": app_row,
        "llm_prompt": prompt_preview,
        "saved_to_to_apply": saved_to_to_apply,
    }


@app.post("/api/generate")
async def generate(req: GenerateRequest) -> dict[str, Any]:
    return _generate_resume(req, reanalyze=True)


@app.post("/api/apply-feedback")
async def apply_feedback(req: ApplyFeedbackRequest) -> dict[str, Any]:
    """Save feedback to job context, regenerate resume (overwrite), re-score."""
    slug, link_key = _resolve_slug_and_key(
        req.job_link, req.company, req.role_title, req.slug
    )
    process_feedback(
        slug,
        req.feedback,
        req.company,
        role=req.role_title,
        jd_text=req.jd_text,
        resume_text=load_resume_text(),
    )
    gen = GenerateRequest(
        company=req.company,
        role_title=req.role_title,
        job_link=req.job_link,
        jd_text=req.jd_text,
        feedback=req.feedback,
        slug=slug,
    )
    result = _generate_resume(gen, reanalyze=True)
    result["job_context"] = load_job_context(slug)
    return result


def _discover_slug_context(row: dict[str, Any]) -> tuple[str, str]:
    return _resolve_slug_and_key(
        row.get("job_link") or "",
        row.get("company") or "",
        row.get("job_title") or "",
    )


def _generate_resume(req: GenerateRequest, reanalyze: bool = True) -> dict[str, Any]:
    slug, link_key = _resolve_slug_and_key(
        req.job_link, req.company, req.role_title, req.slug
    )
    existing = get_application_by_job_link_key(link_key) or get_application(slug)
    analysis = None
    if existing and not reanalyze:
        analysis = existing.get("analysis_json")
    if not analysis:
        try:
            from app.services.llm_usage import usage_meta

            analysis = analyze_jd(
                req.jd_text,
                req.company,
                req.role_title,
                slug=slug,
                usage_meta=usage_meta(
                    source="generate",
                    job_link_key=link_key,
                    company=req.company,
                    role_title=req.role_title,
                    job_link=req.job_link or "",
                ),
            )
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:
            raise HTTPException(502, f"DeepSeek analysis failed: {e}") from e

    tex_path = generate_latex(slug, req.jd_text, analysis, req.company, req.feedback)
    pdf_path, compile_log = compile_variant(slug)

    feedback_store = {"text": req.feedback} if req.feedback else None
    if existing and existing.get("feedback_json"):
        prev = existing["feedback_json"]
        if isinstance(prev, dict) and prev.get("text"):
            feedback_store = prev
            if req.feedback:
                feedback_store = {
                    "text": prev["text"] + "\n---\n" + req.feedback
                }

    app_row = upsert_application(
        {
            "slug": slug,
            "job_link_key": link_key,
            "company": req.company,
            "role_title": req.role_title,
            "job_link": normalize_job_link(req.job_link) if req.job_link else req.job_link,
            "jd_text": req.jd_text,
            "jd_path": str((ROOT / "jobs" / f"{slug}.md").relative_to(ROOT)),
            "analysis": analysis,
            "resume_tex_path": str(tex_path.relative_to(ROOT)),
            "resume_pdf_path": str(pdf_path.relative_to(ROOT)) if pdf_path else None,
            "feedback": feedback_store,
            "status": "generated" if pdf_path else "tex_only",
        }
    )
    return {
        "slug": slug,
        "job_link_key": link_key,
        "tex_path": str(tex_path.relative_to(ROOT)),
        "pdf_path": str(pdf_path.relative_to(ROOT)) if pdf_path else None,
        "pdf_url": f"/api/download/variant/{slug}?t={app_row.get('updated_at', '')}"
        if pdf_path
        else None,
        "compile_log": compile_log,
        "analysis": analysis,
        "application": app_row,
    }


@app.get("/api/applications")
async def applications() -> list[dict[str, Any]]:
    return list_applications()


@app.get("/api/applications/{slug}")
async def application(slug: str) -> dict[str, Any]:
    row = get_application(slug)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.post("/api/applications/{slug}/restore-tracker")
async def application_restore_tracker(slug: str) -> dict[str, Any]:
    """Move job back to Discover tab (undo Move to Applications)."""
    from app.services.discovered_jobs import restore_application_to_tracker

    try:
        result = restore_application_to_tracker(slug)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not result:
        raise HTTPException(404, "not found")
    return {"ok": True, **result}


@app.patch("/api/applications/{slug}")
async def patch_application(slug: str, body: ApplicationUpdate) -> dict[str, Any]:
    row = update_application_fields(
        slug,
        company_email=body.company_email,
        applied_date=body.applied_date,
        job_link=body.job_link,
        status=body.status,
        user_notes=body.user_notes,
        feedback={"text": body.feedback} if body.feedback else None,
    )
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.get("/api/candidate-profile")
async def get_candidate_profile() -> dict[str, str]:
    return {"content": load_candidate_profile()}


@app.get("/api/match-config")
async def get_match_config() -> dict[str, Any]:
    """Active crawl/analyze targeting rules from config/match_criteria.json (see GET /api/user-config)."""
    return export_config_summary()


@app.get("/api/discover/jobs")
async def discover_jobs(
    min_score: int | None = None,
    bucket: str = "new",
    include_disliked: bool = False,
) -> dict[str, Any]:
    jobs = list_discovered_jobs(
        min_score=min_score,
        bucket=bucket,
        include_disliked=include_disliked,
    )
    b = (bucket or "new").strip().lower()
    return {
        "jobs": jobs,
        "count": len(jobs),
        "bucket": b,
        "counts": discover_bucket_counts(min_score=min_score),
    }


@app.get("/api/discover/jobs/{job_link_key}")
async def discover_job_detail(job_link_key: str) -> dict[str, Any]:
    row = get_discovered_job(job_link_key)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.post("/api/discover/jobs/{job_link_key}/reaction")
async def discover_job_reaction(
    job_link_key: str, req: DiscoverReactionRequest
) -> dict[str, Any]:
    if req.reaction == "applied":
        from app.services.discovered_jobs import mark_discovered_as_applied

        result = mark_discovered_as_applied(job_link_key)
        if not result:
            raise HTTPException(404, "not found")
        return {"ok": True, **result}
    try:
        row = update_discovered_reaction(job_link_key, req.reaction)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not row:
        raise HTTPException(404, "not found")
    return {"ok": True, "job": row}


@app.post("/api/discover/jobs/{job_link_key}/fetch")
async def discover_job_fetch(job_link_key: str) -> dict[str, Any]:
    """Full page fetch + LLM extract; updates the discovered_jobs row."""
    row = get_discovered_job(job_link_key)
    if not row:
        raise HTTPException(404, "not found")
    link = row.get("job_link") or ""
    if not link:
        raise HTTPException(400, "job has no link")
    if discovered_job_has_extract(row):
        return {
            "ok": True,
            "cached": True,
            "job": row,
            "status_message": "Already fetched — skipped LLM extract",
        }
    from app.services.llm_usage import usage_meta

    company_row = row.get("company") or ""
    title_row = row.get("job_title") or ""
    try:
        result = await asyncio.to_thread(
            fetch_job_from_url,
            link,
            usage_meta=usage_meta(
                source="discover_fetch",
                job_link_key=job_link_key,
                company=company_row,
                role_title=title_row,
                job_link=link,
            ),
            skip_title_gate=True,
        )
    except Exception as e:
        raise HTTPException(502, f"Job fetch failed: {e}") from e
    if result.get("skipped_llm"):
        from app.services.discovered_skip import save_skipped_discovered

        saved = save_skipped_discovered(
            job_link=link,
            company=company_row,
            title=title_row,
            reason=result.get("skip_reason") or "title gate",
            source_board=row.get("source_board") or "",
            posted_at=row.get("posted_at") or "",
        )
        return {**result, "job": saved, "skipped_llm": True}
    profile = result.get("job_profile") or {}
    company = result.get("company") or company_row or profile.get("company", "")
    title = result.get("role_title") or title_row or profile.get("job_title", "")
    jd_text = result.get("jd_text") or row.get("jd_text") or ""
    updated = upsert_discovered_from_payload(
        job_link=link,
        company=company,
        title=title,
        jd_text=jd_text,
        job_profile=profile,
        analysis=row.get("analysis"),
        status="fetched",
    )
    return {**result, "job": updated}


@app.post("/api/discover/jobs/{job_link_key}/analyze")
async def discover_job_analyze(job_link_key: str) -> dict[str, Any]:
    """Re-run JD vs resume analysis; updates match score on discovered_jobs."""
    row = get_discovered_job(job_link_key)
    if not row:
        raise HTTPException(404, "not found")
    if discovered_job_has_analysis(row):
        return {
            "ok": True,
            "cached": True,
            "analysis": row.get("analysis") or {},
            "job": row,
        }
    jd_text = (row.get("jd_text") or "").strip()
    if len(jd_text) < 20:
        raise HTTPException(400, "JD too short — use Fetch details first")
    company = row.get("company") or ""
    title = row.get("job_title") or ""
    link = row.get("job_link") or ""
    from app.services.llm_usage import usage_meta

    try:
        analysis = analyze_jd(
            jd_text,
            company,
            title,
            usage_meta=usage_meta(
                source="discover_analyze",
                job_link_key=job_link_key,
                company=company,
                role_title=title,
                job_link=link,
            ),
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        raise HTTPException(502, f"Analysis failed: {e}") from e
    updated = upsert_discovered_from_payload(
        job_link=link,
        company=company,
        title=title,
        jd_text=jd_text,
        job_profile=row.get("job_profile"),
        analysis=analysis,
        status="analyzed",
    )
    return {"ok": True, "analysis": analysis, "job": updated}


@app.get("/api/discover/jobs/{job_link_key}/context")
async def discover_job_context(job_link_key: str) -> dict[str, Any]:
    row = get_discovered_job(job_link_key)
    if not row:
        raise HTTPException(404, "not found")
    slug, key = _discover_slug_context(row)
    return {"slug": slug, "job_link_key": key, "job_context": load_job_context(slug)}


@app.post("/api/discover/jobs/{job_link_key}/feedback")
async def discover_job_feedback(
    job_link_key: str, req: DiscoverFeedbackRequest
) -> dict[str, Any]:
    row = get_discovered_job(job_link_key)
    if not row:
        raise HTTPException(404, "not found")
    jd_text = (row.get("jd_text") or "").strip()
    if len(jd_text) < 20:
        raise HTTPException(400, "Fetch details first — JD text is too short")

    company = row.get("company") or ""
    title = row.get("job_title") or ""
    link = row.get("job_link") or ""
    slug, key = _discover_slug_context(row)
    process_feedback(
        slug,
        req.feedback,
        company,
        role=title,
        jd_text=jd_text,
        resume_text=load_resume_text(),
    )
    gen = GenerateRequest(
        company=company,
        role_title=title,
        job_link=link,
        jd_text=jd_text,
        feedback=req.feedback,
        slug=slug,
    )
    result = _generate_resume(gen, reanalyze=True)
    ctx = load_job_context(slug)
    result["job_context"] = ctx
    try:
        upsert_discovered_from_payload(
            job_link=link,
            company=company,
            title=title,
            jd_text=jd_text,
            job_profile=row.get("job_profile"),
            analysis=result.get("analysis"),
            status="generated",
        )
    except Exception:
        pass
    return result


@app.post("/api/crawl/run")
async def crawl_run() -> dict[str, Any]:
    try:
        return start_crawl()
    except Exception as e:
        raise HTTPException(502, f"Crawl failed: {e}") from e


@app.get("/api/crawl/status")
async def crawl_status_endpoint() -> dict[str, Any]:
    st = crawl_status()
    st["analyzer"] = analysis_status()
    return st


@app.get("/api/discover/analyzer/status")
async def discover_analyzer_status_endpoint() -> dict[str, Any]:
    return analysis_status()


@app.post("/api/crawl/pause")
async def crawl_pause() -> dict[str, Any]:
    ok = request_pause_crawl()
    st = crawl_status()
    st["ok"] = ok
    if not ok:
        st["message"] = "No active crawl to pause"
    return st


@app.post("/api/crawl/resume")
async def crawl_resume() -> dict[str, Any]:
    ok = request_resume_crawl()
    st = crawl_status()
    st["ok"] = ok
    if not ok:
        st["message"] = "Crawl is not paused"
    return st


@app.post("/api/db/clear")
async def clear_database() -> dict[str, Any]:
    import time

    crawl_stopped = request_cancel_crawl()
    if crawl_stopped:
        for _ in range(24):
            if not crawl_status().get("running"):
                break
            time.sleep(0.25)
    counts = clear_all_data()
    return {
        "ok": True,
        "deleted": counts,
        "crawl_stopped": crawl_stopped,
    }


class CrawlSourceCreate(BaseModel):
    company: str = Field(..., min_length=1)
    type: str = Field(..., min_length=1)
    board: str = Field(..., min_length=1)
    category: str = ""
    enabled: bool | None = None
    note: str = ""


class CrawlSourceUrlCreate(BaseModel):
    url: str = Field(..., min_length=4)


class CrawlSourcePatch(BaseModel):
    enabled: bool | None = None
    note: str | None = None
    url: str | None = None
    urls: list[dict[str, Any]] | None = None
    company: str | None = None


@app.get("/api/crawl/sources")
async def crawl_sources_list() -> dict[str, Any]:
    return list_sources_payload()


@app.get("/api/crawl/sources/{source_id}/diagnose")
async def crawl_sources_diagnose(source_id: str) -> dict[str, Any]:
    source = next((s for s in load_crawl_sources() if s["id"] == source_id), None)
    if not source:
        raise HTTPException(404, "source not found")
    try:
        return await asyncio.to_thread(diagnose_board_listings, source)
    except Exception as e:
        return {
            "source": source.get("company") or source_id,
            "totals": {
                "raw_links": 0,
                "candidate_links": 0,
                "matched_links": 0,
                "ignored_links": 0,
                "stale_links": 0,
                "duplicate_links": 0,
                "errors": 1,
            },
            "seeds": [
                {
                    "label": source.get("company") or source_id,
                    "url": source.get("crawl_url") or source.get("board"),
                    "errors": [f"{type(e).__name__}: {e}"],
                }
            ],
        }


@app.post("/api/crawl/sources")
async def crawl_sources_add(req: CrawlSourceCreate) -> dict[str, Any]:
    try:
        row = add_source(
            company=req.company,
            type=req.type,
            board=req.board,
            category=req.category,
            enabled=req.enabled,
            note=req.note,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"source": row}


@app.post("/api/crawl/sources/url")
async def crawl_sources_add_url(req: CrawlSourceUrlCreate) -> dict[str, Any]:
    try:
        row = add_source_url(req.url)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"source": row}


@app.patch("/api/crawl/sources/{source_id}")
async def crawl_sources_patch(source_id: str, req: CrawlSourcePatch) -> dict[str, Any]:
    try:
        if req.urls is not None:
            row = update_source_urls(
                source_id,
                urls=req.urls,
                company=req.company or "",
                enabled=req.enabled,
            )
        elif req.url is not None:
            row = update_source_url(
                source_id,
                url=req.url,
                company=req.company or "",
                enabled=req.enabled,
            )
        else:
            row = update_source(
                source_id,
                **req.model_dump(exclude_unset=True),
            )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not row:
        raise HTTPException(404, "source not found")
    return {"source": row}


@app.delete("/api/crawl/sources/{source_id}")
async def crawl_sources_delete(source_id: str) -> dict[str, Any]:
    if not delete_source(source_id):
        raise HTTPException(404, "source not found")
    return {"ok": True}


def run() -> None:
    import uvicorn

    port = int(os.environ.get("PORT", "8765"))
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, reload=True)


if __name__ == "__main__":
    run()
