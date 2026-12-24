"""60-90s English YouTube Short drafter condensed from article.md (Step 1.28)."""

from __future__ import annotations

from pathlib import Path

from marginnotes import jobs
from marginnotes.config import REPO_ROOT
from marginnotes.llm import generate_text
from marginnotes.models import ShortScript

EDITORIAL_PROMPT_PATH = REPO_ROOT / "prompts" / "editorial_prompt.txt"


def _next_short_version(job_dir: Path) -> int:
    existing = sorted(job_dir.glob("short_v*.json"))
    nums = [int(p.stem.replace("short_v", "")) for p in existing if p.stem.replace("short_v", "").isdigit()]
    return (max(nums) + 1) if nums else 1


def draft_short(
    job_id: str,
    *,
    feedback: str = "",
    jobs_root: Path | None = None,
    force: bool = False,
) -> ShortScript:
    """Condense jobs/<id>/article.md into a strict 60-90s English ShortScript JSON."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    article_path = job_dir / "article.md"
    if not article_path.exists():
        raise FileNotFoundError(f"Missing {article_path}. Run draft_newsletter first.")

    article_text = article_path.read_text(encoding="utf-8")
    payload = {
        "article_hash": jobs.compute_input_hash(article_text),
        "feedback": feedback,
    }
    short_path = job_dir / "short.json"
    if not force and short_path.exists() and not jobs.should_run_stage(job_id, "draft_short", payload, jobs_root=jobs_root):
        return ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))

    editorial_rules = EDITORIAL_PROMPT_PATH.read_text(encoding="utf-8") if EDITORIAL_PROMPT_PATH.exists() else ""
    feedback_section = f"\nAUTHOR FEEDBACK TO INCORPORATE:\n{feedback}\n" if feedback else ""

    prompt = f"""{editorial_rules}

TASK: Condense the English newsletter below into a crisp **60–90 second English YouTube Short** (155–215 spoken English words total across 6–8 scenes).
- Single source of truth: ONLY use facts, numbers, parallels, and thesis from the article below.
- Follow the exact 5-beat Margin Notes arc across the scenes:
  1. **Scene 1 (Hook):** The Indian event/news + surprising thesis.
  2. **Scenes 2–3 (Analysis & Steelman):** What is really happening and the strongest opposing view.
  3. **Scenes 4–5 (Deep Origins):** The philosophical, psychological, or sociological root cause behind it.
  4. **Scene 6 (Parallel from Elsewhere):** The grounded parallel example from another country or history.
  5. **Scenes 7–8 (Suggestions & CTA):** Concrete suggestion(s) for improvement + pointer to the full newsletter.
- Mark 2 scenes (20–30% of runtime) as `"visual_type": "ai_animated"` for showcase cloud I2V animation.
- Mark 1 scene as `"visual_type": "chart"` if the article contains numeric comparison data.
- Keep `on_screen_text` <= 7 words per scene.
- For `visual_prompt` on `photo` / `ai_image` / `ai_animated` scenes, write **concrete, literal real-world subjects & places** (e.g., `"New Delhi railway station crowd India"`, `"Delhi Metro platform commuters"`, `"19th century London crowded street"`, `"Indian public park pedestrian plaza"`) — NEVER vague style buzzwords (`stunning`, `split`, `sepia tone`, `well-designed`, `classical library`, `branding overlay`).
- Natural conversational English spoken in the author's voice.
{feedback_section}
NEWSLETTER (article.md):
{article_text[:12000]}

Return ONLY valid JSON matching this schema:
{{
  "job_id": "{job_id}",
  "title": "Punchy YouTube Short title (<= 70 chars)",
  "hook": "Opening 1-sentence spoken hook",
  "realistic_ai_visuals": true,
  "cta": "Full deep-dive newsletter linked in description.",
  "scenes": [
    {{
      "scene_id": 1,
      "narration": "Spoken English narration for this scene (20-32 words)",
      "on_screen_text": "3-6 word badge",
      "visual_type": "ai_animated | ai_image | chart | diagram | photo",
      "visual_prompt": "Clean vertical 9:16 visual or motion prompt",
      "sfx": "none | whoosh | pop | chart_tick | ding",
      "chart_spec": null
    }}
  ]
}}
"""
    try:
        res = generate_text(prompt, use_pro=False, json_mode=True, response_schema=ShortScript)
        raw = res.as_json()
        version = _next_short_version(job_dir)
        raw["job_id"] = job_id
        raw["version"] = version
        script = ShortScript.model_validate(raw)

        # If outside 55-90s bounds, request one targeted tightening/expansion pass
        if not script.check_duration_bounds(55.0, 90.0):
            adjust_dir = "tighten" if script.estimated_total_sec > 90.0 else "expand slightly"
            fix_prompt = (
                f"The Short script below estimates to {script.estimated_total_sec:.1f}s, "
                f"outside the required 60–85s window (160–210 spoken words). "
                f"Please {adjust_dir} the narration across scenes while preserving all facts and JSON schema.\n\n"
                f"{script.model_dump_json(indent=2)}"
            )
            res2 = generate_text(fix_prompt, use_pro=False, json_mode=True, response_schema=ShortScript)
            raw2 = res2.as_json()
            raw2["job_id"] = job_id
            raw2["version"] = version
            script = ShortScript.model_validate(raw2)

        # Hard guardrail: never allow synthetic charts without a cited source_url
        for sc in script.scenes:
            if sc.visual_type == "chart":
                src = (sc.chart_spec.source_url if sc.chart_spec else "").strip()
                if not src or not src.startswith("http"):
                    sc.visual_type = "diagram"
                    sc.chart_spec = None

        serialized = script.model_dump_json(indent=2) + "\n"
        short_path.write_text(serialized, encoding="utf-8")
        (job_dir / f"short_v{version}.json").write_text(serialized, encoding="utf-8")

        jobs.mark_stage_done(
            job_id,
            "draft_short",
            payload,
            artifacts=["short.json", f"short_v{version}.json"],
            metadata={
                "version": version,
                "estimated_sec": script.estimated_total_sec,
                "scene_count": len(script.scenes),
            },
            jobs_root=jobs_root,
        )
        try:
            from marginnotes.docs_sync import push_short_doc

            push_short_doc(job_id, version=version, jobs_root=jobs_root)
        except Exception:
            pass
        try:
            from marginnotes.cleanup import prune_job_storage

            prune_job_storage(job_id, jobs_root=jobs_root)
        except Exception:
            pass
        return script
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "draft_short", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
