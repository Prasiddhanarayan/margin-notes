"""English newsletter drafter (1,000-1,500 words + visual slots) (Steps 1.26-1.27)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import REPO_ROOT
from marginnotes.llm import generate_text
from marginnotes.models import NewsletterDraft
from marginnotes.sheets import ControlPanelClient

EDITORIAL_PROMPT_PATH = REPO_ROOT / "prompts" / "editorial_prompt.txt"


def _load_editorial_prompt() -> str:
    return EDITORIAL_PROMPT_PATH.read_text(encoding="utf-8") if EDITORIAL_PROMPT_PATH.exists() else ""


def _next_version(job_dir: Path, prefix: str = "article_v", suffix: str = ".md") -> int:
    existing = sorted(job_dir.glob(f"{prefix}*{suffix}"))
    if not existing:
        return 1
    nums = []
    for p in existing:
        stem = p.stem.replace(prefix, "")
        if stem.isdigit():
            nums.append(int(stem))
    return (max(nums) + 1) if nums else 1


def draft_newsletter(
    job_id: str,
    *,
    feedback: str = "",
    jobs_root: Path | None = None,
    sheet_client: ControlPanelClient | None = None,
    sync_sheet: bool = True,
    force: bool = False,
) -> NewsletterDraft:
    """Generate a 1,000-1,500 word English newsletter from sources.json with visual slots."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    sources_path = job_dir / "sources.json"
    if not sources_path.exists():
        raise FileNotFoundError(f"Missing {sources_path}. Run research stage first.")

    sources_text = sources_path.read_text(encoding="utf-8")
    payload = {
        "topic": job_data.get("topic", ""),
        "angle": job_data.get("angle", ""),
        "sources_hash": jobs.compute_input_hash(sources_text),
        "feedback": feedback,
    }

    meta_path = job_dir / "newsletter_meta.json"
    if (
        not force
        and meta_path.exists()
        and (job_dir / "article.md").exists()
        and not jobs.should_run_stage(job_id, "draft_newsletter", payload, jobs_root=jobs_root)
    ):
        return NewsletterDraft.model_validate_json(meta_path.read_text(encoding="utf-8"))

    editorial_rules = _load_editorial_prompt()
    feedback_section = f"\nAUTHOR FEEDBACK TO INCORPORATE:\n{feedback}\n" if feedback else ""

    prompt = f"""{editorial_rules}

TASK: Write a 1,000–1,500 word English newsletter issue for Margin Notes based ONLY on the verified evidence pack below.
Include 2–4 rich visual slots (at least 1 chart if numeric data exists, plus AI illustration, diagram, or attributed photo) embedded as HTML comments `<!-- VISUAL:slot_1 -->`, `<!-- VISUAL:slot_2 -->`, etc., inside `markdown_body`.

TOPIC: {job_data.get('topic', '')}
ANGLE: {job_data.get('angle', '')}
{feedback_section}
EVIDENCE PACK (sources.json):
{sources_text[:14000]}

Return ONLY valid JSON matching this schema:
{{
  "job_id": "{job_id}",
  "title": "Sharp editorial headline",
  "subtitle": "1-sentence dek",
  "thesis": "Single falsifiable thesis statement",
  "markdown_body": "Full 1,000-1,500 word English Markdown article with inline [source](url) links and <!-- VISUAL:slot_1 --> markers",
  "takeaways": ["Bullet 1", "Bullet 2", "Bullet 3"],
  "visual_slots": [
    {{
      "slot_id": "slot_1",
      "kind": "chart | ai_image | diagram | photo",
      "caption": "Short descriptive caption",
      "prompt_or_query": "Image generation prompt, diagram spec, or photo search query",
      "chart_spec": null
    }}
  ],
  "citations": ["https://exact-url-from-sources"]
}}
"""
    try:
        res = generate_text(prompt, use_pro=True, json_mode=True)
        raw = res.as_json()
        version = _next_version(job_dir, "article_v", ".md")
        raw["job_id"] = job_id
        raw["version"] = version
        draft = NewsletterDraft.model_validate(raw)

        full_md = (
            f"# {draft.title}\n\n"
            f"*{draft.subtitle}*\n\n"
            f"{draft.markdown_body.strip()}\n\n"
            "## Margin Notes Takeaways\n"
            + "\n".join(f"- {t}" for t in draft.takeaways)
            + "\n"
        )

        article_path = job_dir / "article.md"
        versioned_path = job_dir / f"article_v{version}.md"
        article_path.write_text(full_md, encoding="utf-8")
        versioned_path.write_text(full_md, encoding="utf-8")
        meta_path.write_text(draft.model_dump_json(indent=2) + "\n", encoding="utf-8")

        jobs.mark_stage_done(
            job_id,
            "draft_newsletter",
            payload,
            artifacts=["article.md", f"article_v{version}.md", "newsletter_meta.json"],
            metadata={"version": version, "word_count": draft.word_count, "tokens": res.prompt_tokens + res.completion_tokens},
            jobs_root=jobs_root,
        )
        jobs.update_job_status(job_id, "Drafted", jobs_root=jobs_root)

        if sync_sheet:
            client = sheet_client or ControlPanelClient()
            client.append_draft(
                job_id=job_id,
                version=f"v{version}",
                newsletter_link=str(article_path),
                short_summary=f"{draft.title} ({draft.word_count} words)",
                factcheck_flags="Pending fact-check",
            )
            client.update_topic(job_id, {"Status": "Drafted"})
            client.append_log(
                job_id,
                stage="draft_newsletter",
                status="done",
                message=f"Drafted v{version} ({draft.word_count} words, {len(draft.visual_slots)} visuals)",
            )

        return draft
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "draft_newsletter", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
