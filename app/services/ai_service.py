"""LLM service — DeepSeek (OpenAI-compatible) with OpenAI fallback."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.services.candidate_profile import load_candidate_profile
from app.services.llm_usage import record_from_chat
from app.services.prompt_loader import build_prompt, preview_prompt

ROOT = Path(__file__).resolve().parents[2]


def ai_enabled() -> bool:
    return os.environ.get("AI_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def ai_unavailable_message() -> str:
    if not ai_enabled():
        return "AI mode is disabled. Set AI_ENABLED=1 and restart to use DeepSeek/OpenAI."
    return "DEEPSEEK_API_KEY is not set. Add it to .env and restart the app."


def _load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
    except ImportError:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())


class AIService:
    """DeepSeek or OpenAI via compatible client (same pattern as aiMindMaps)."""

    def __init__(self) -> None:
        _load_env()
        self.provider = "none"
        self.client = None
        self.model = ""

        if not ai_enabled():
            self.provider = "disabled"
            return

        deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if deepseek_key:
            from openai import OpenAI

            self.client = OpenAI(
                api_key=deepseek_key,
                base_url=os.environ.get(
                    "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
                ),
            )
            self.model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
            self.provider = "deepseek"
            return

        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if openai_key:
            from openai import OpenAI

            self.client = OpenAI(api_key=openai_key)
            self.model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
            self.provider = "openai"

    @property
    def available(self) -> bool:
        return self.client is not None

    def _chat_json(
        self,
        system: str,
        user: str,
        temperature: float = 0.2,
        *,
        prompt_set: str,
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not self.client:
            raise RuntimeError("No LLM API key configured")
        response = None
        content = ""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                stream=False,
            )
            content = response.choices[0].message.content or "{}"
            parsed = _parse_json_response(content)
            record_from_chat(
                prompt_set=prompt_set,
                provider=self.provider,
                model=self.model,
                system=system,
                user=user,
                output_text=content,
                response=response,
                usage_meta=usage_meta,
                ok=True,
            )
            return parsed
        except Exception as e:
            record_from_chat(
                prompt_set=prompt_set,
                provider=self.provider,
                model=self.model,
                system=system,
                user=user,
                output_text=content,
                response=response,
                usage_meta=usage_meta,
                ok=False,
                error=str(e),
            )
            raise

    def _chat_text(
        self,
        system: str,
        user: str,
        temperature: float = 0.2,
        *,
        prompt_set: str,
        usage_meta: dict[str, str] | None = None,
    ) -> str:
        if not self.client:
            raise RuntimeError("No LLM API key configured")
        response = None
        content = ""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                stream=False,
            )
            content = response.choices[0].message.content or ""
            record_from_chat(
                prompt_set=prompt_set,
                provider=self.provider,
                model=self.model,
                system=system,
                user=user,
                output_text=content,
                response=response,
                usage_meta=usage_meta,
                ok=True,
            )
            return content
        except Exception as e:
            record_from_chat(
                prompt_set=prompt_set,
                provider=self.provider,
                model=self.model,
                system=system,
                user=user,
                output_text=content,
                response=response,
                usage_meta=usage_meta,
                ok=False,
                error=str(e),
            )
            raise

    def analyze_jd_with_resume(
        self,
        jd: str,
        company: str,
        role: str,
        resume_text: str,
        *,
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Full JD vs resume analysis — prompts from prompts/analyze_jd.*"""
        system, user = build_prompt(
            "analyze_jd",
            company=company or "(unknown)",
            role=role or "(unknown)",
            jd=jd[:16000],
            resume=resume_text[:20000],
            candidate_profile=load_candidate_profile(),
        )
        return self._chat_json(
            system,
            user,
            temperature=0.25,
            prompt_set="analyze_jd",
            usage_meta=usage_meta,
        )

    def preview_analyze_jd(
        self, jd: str, company: str, role: str, resume_text: str
    ) -> dict[str, Any]:
        return preview_prompt(
            "analyze_jd",
            company=company or "(unknown)",
            role=role or "(unknown)",
            jd=jd[:16000],
            resume=resume_text[:20000],
            candidate_profile=load_candidate_profile(),
            truncate_html=0,
        )

    def extract_job_from_page(
        self,
        url: str,
        html: str,
        html_metadata: str = "",
        *,
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Extract job fields — prompts from prompts/extract_job.*"""
        system, user = build_prompt(
            "extract_job",
            url=url,
            html=html,
            html_metadata=html_metadata or "(none)",
        )
        meta = dict(usage_meta or {})
        if not meta.get("job_link"):
            meta["job_link"] = url
        return self._chat_json(
            system,
            user,
            temperature=0.15,
            prompt_set="extract_job",
            usage_meta=meta,
        )

    def preview_extract_job(
        self, url: str, html: str, html_metadata: str = ""
    ) -> dict[str, Any]:
        return preview_prompt(
            "extract_job",
            url=url,
            html=html,
            html_metadata=html_metadata or "(none)",
        )

    def parse_feedback(
        self,
        text: str,
        company: str,
        *,
        role: str = "",
        jd_text: str = "",
        resume_text: str = "",
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        system, user = build_prompt(
            "parse_feedback",
            company=company,
            role=role or "(unknown)",
            feedback=text,
            jd=jd_text[:12000],
            resume=resume_text[:20000],
        )
        try:
            return self._chat_json(
                system, user, prompt_set="parse_feedback", usage_meta=usage_meta
            )
        except Exception:
            return None

    def refine_slug(
        self,
        url: str,
        company: str,
        role: str,
        proposed: str,
        *,
        usage_meta: dict[str, str] | None = None,
    ) -> str | None:
        system, user = build_prompt(
            "refine_slug",
            url=url,
            company=company,
            role=role,
            proposed=proposed,
        )
        try:
            data = self._chat_json(
                system,
                user,
                temperature=0,
                prompt_set="refine_slug",
                usage_meta=usage_meta,
            )
            s = data.get("slug", "")
            if s:
                return re.sub(r"[^a-zA-Z0-9_]+", "_", s).strip("_").lower()[:24]
        except Exception:
            return None
        return None

    def rewrite_base_resume_latex(
        self,
        instructions: str,
        resume_text: str,
        *,
        usage_meta: dict[str, str] | None = None,
    ) -> str:
        system, user = build_prompt(
            "base_resume_rewrite",
            instructions=instructions,
            resume=resume_text[:30000],
        )
        return _strip_code_fence(
            self._chat_text(
                system,
                user,
                temperature=0.15,
                prompt_set="base_resume_rewrite",
                usage_meta=usage_meta,
            )
        )

    def infer_role_years(
        self,
        title: str,
        company: str,
        jd_text: str,
        *,
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        system, user = build_prompt(
            "infer_role_years",
            title=title,
            company=company or "(unknown)",
            jd=jd_text[:8000],
        )
        return self._chat_json(
            system,
            user,
            temperature=0,
            prompt_set="infer_role_years",
            usage_meta=usage_meta,
        )

    def score_match_deterministic(
        self,
        *,
        jd: str,
        company: str,
        role: str,
        resume_text: str,
        analysis_summary: str,
        rubric_version: str = "1",
        usage_meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Second-pass 0–100 score — OR-language groups, reproducible rubric."""
        from app.services.match_config import analyze_int, analyze_phrase_list
        from app.services.match_scorer import adjacent_skills_for_prompt

        tone_vars = {
            "tone_bad_below": str(analyze_int("tone_bad_below", 38)),
            "tone_warn_below": str(analyze_int("tone_warn_below", 55)),
            "tone_good_from": str(analyze_int("tone_good_from", 72)),
        }
        system, user = build_prompt(
            "score_match",
            company=company or "(unknown)",
            role=role or "(unknown)",
            jd=jd[:14000],
            resume=resume_text[:18000],
            candidate_profile=load_candidate_profile(),
            analysis_summary=analysis_summary[:6000],
            language_gap_markers=", ".join(analyze_phrase_list("language_gap_markers")),
            adjacent_skills_json=adjacent_skills_for_prompt(),
            rubric_version=rubric_version,
            **tone_vars,
        )
        for key, value in tone_vars.items():
            system = system.replace("{{" + key + "}}", value)
        return self._chat_json(
            system,
            user,
            temperature=0,
            prompt_set="score_match",
            usage_meta=usage_meta,
        )


def _parse_json_response(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        lines = content.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()
    m = re.search(r"\{.*\}", content, re.DOTALL)
    if m:
        content = m.group(0)
    content = re.sub(r",\s*}", "}", content)
    content = re.sub(r",\s*]", "]", content)
    return json.loads(content)


def _strip_code_fence(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def get_ai_service() -> AIService:
    return AIService()
