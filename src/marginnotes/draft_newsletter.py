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
Organize `markdown_body` organically across our 5 narrative beats — using **original, mature, magazine-grade `##` section titles** (NEVER copy template labels like "The Indian Event & Sharp Thesis", "Analysis & Steelmanning", "Deep Origins", "A Parallel from Elsewhere", or "Constructive Suggestions for Improvement", and NEVER write childish meta-narration like "Our thesis is precise" or "However, we must steelman"):
1. Ground the reader in the specific Indian event/phenomenon and establish a sharp, falsifiable thesis.
2. Dissect the economic, political, or social mechanics — presenting the strongest opposing case charitably before critiquing it.
3. Trace the phenomenon to its deeper philosophical, psychological, and sociological roots.
4. Draw a grounded parallel from another country, society, or historical era (`parallel_examples` / `parallel_sources` in the evidence pack) — showing what rhymes and where India differs. Never invent dates or statistics not in the evidence pack.
5. Close with 2–4 concrete, realistic, trade-off-aware institutional, policy, or civic improvements under the Freedom Filter.

Include 2–3 rich visual slots embedded as HTML comments `<!-- VISUAL:slot_1 -->`, `<!-- VISUAL:slot_2 -->`, etc., inside `markdown_body`. ONLY use `kind: "chart"` if exact numeric data points literally exist in `sources.json` (never invent index scores like 90/45/15); otherwise use `kind: "photo"` (with literal concrete Wikimedia search keywords in `prompt_or_query`, e.g. `"New Delhi Metro station commuters India"`) or `kind: "diagram"`.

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
  "markdown_body": "Full 1,000-1,500 word English Markdown article following the 5-part arc with inline [source](url) links and <!-- VISUAL:slot_1 --> markers",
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
        res = generate_text(prompt, use_pro=True, json_mode=True, response_schema=NewsletterDraft)
        raw = res.as_json()
        version = _next_version(job_dir, "article_v", ".md")
        raw["job_id"] = job_id
        raw["version"] = version
        normalized_slots = []
        for idx, slot in enumerate(raw.get("visual_slots") or [], start=1):
            if not isinstance(slot, dict):
                continue
            s = dict(slot)
            if not s.get("slot_id"):
                s["slot_id"] = f"slot_{idx}"
            if s.get("prompt_or_query") is None:
                s["prompt_or_query"] = ""
            normalized_slots.append(s)
        raw["visual_slots"] = normalized_slots
        draft = NewsletterDraft.model_validate(raw)

        body_clean = draft.markdown_body.strip()
        # Strip duplicate Takeaways block if Gemini already appended one inside markdown_body
        import re as _re

        body_clean = _re.split(r"\n##\s+Margin Notes Takeaways\b", body_clean, maxsplit=1)[0].strip()

        full_md = (
            f"# {draft.title}\n\n"
            f"*{draft.subtitle}*\n\n"
            f"{body_clean}\n\n"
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

        doc_info = None
        try:
            from marginnotes.docs_sync import push_newsletter_doc

            doc_info = push_newsletter_doc(job_id, version=version, jobs_root=jobs_root)
        except Exception:
            doc_info = None

        try:
            from marginnotes.cleanup import prune_job_storage

            prune_job_storage(job_id, jobs_root=jobs_root)
        except Exception:
            pass

        if sync_sheet:
            client = sheet_client or ControlPanelClient()
            nl_link = doc_info["url"] if doc_info and doc_info.get("url") else str(article_path)
            client.append_draft(
                job_id=job_id,
                version=f"v{version}",
                newsletter_link=nl_link,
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
