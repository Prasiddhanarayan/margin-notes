"""Gate 1 & Gate 2 human-in-the-loop revision loop (Step 1.29).

Supports separate Revise Newsletter and Revise Short checkboxes from the
Control Panel Sheet as well as direct feedback submissions from the Desktop Web App.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.draft_newsletter import draft_newsletter
from marginnotes.draft_short import draft_short
from marginnotes.sheets import ControlPanelClient


def archive_existing_draft(job_dir: Path, filename: str, version_prefix: str, suffix: str) -> Path | None:
    """Archive an existing file (e.g. article.md -> article_v1.md) before overwriting."""
    current = job_dir / filename
    if not current.exists():
        return None

    existing_versions = sorted(job_dir.glob(f"{version_prefix}*{suffix}"))
    nums = [
        int(p.stem.replace(version_prefix, ""))
        for p in existing_versions
        if p.stem.replace(version_prefix, "").isdigit()
    ]
    next_num = (max(nums) + 1) if nums else 1
    # Avoid duplicating an identical latest archive
    if existing_versions:
        latest = job_dir / f"{version_prefix}{max(nums)}{suffix}"
        if latest.exists() and latest.read_text(encoding="utf-8") == current.read_text(encoding="utf-8"):
            return latest

    archive_path = job_dir / f"{version_prefix}{next_num}{suffix}"
    archive_path.write_text(current.read_text(encoding="utf-8"), encoding="utf-8")
    return archive_path


def run_revision(
    job_id: str,
    feedback: str,
    *,
    revise_newsletter: bool = True,
    revise_short: bool = True,
    jobs_root: Path | None = None,
    sheet_client: ControlPanelClient | None = None,
    sync_sheet: bool = True,
) -> dict[str, Any]:
    """Run a targeted revision on Newsletter and/or Short based on author feedback."""
    if not feedback.strip():
        raise ValueError("Revision requested without feedback text.")

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    result: dict[str, Any] = {"job_id": job_id, "revised": []}

    if revise_newsletter:
        archive_existing_draft(job_dir, "article.md", "article_v", ".md")
        nl = draft_newsletter(
            job_id,
            feedback=feedback,
            jobs_root=jobs_root,
            sheet_client=sheet_client,
            sync_sheet=sync_sheet,
            force=True,
        )
        result["newsletter_version"] = nl.version
        result["revised"].append("newsletter")

    if revise_short:
        archive_existing_draft(job_dir, "short.json", "short_v", ".json")
        sh = draft_short(
            job_id,
            feedback=feedback,
            jobs_root=jobs_root,
            force=True,
        )
        result["short_version"] = sh.version
        result["revised"].append("short")

    if sync_sheet:
        client = sheet_client or ControlPanelClient()
        updates: dict[str, Any] = {"Status": "Drafted"}
        if revise_newsletter:
            updates["Revise Newsletter"] = False
        if revise_short:
            updates["Revise Short"] = False
        client.update_topic(job_id, updates)
        client.append_log(
            job_id,
            stage="revise",
            status="done",
            message=f"Revised {', '.join(result['revised'])} with feedback: {feedback[:120]}",
        )

    return result


def process_sheet_revisions(
    client: ControlPanelClient | None = None,
    jobs_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Scan Topics tab for any row with Revise Newsletter or Revise Short ticked."""
    sheet_client = client or ControlPanelClient()
    results: list[dict[str, Any]] = []
    for row in sheet_client.get_topics():
        rev_nl = bool(row.get("Revise Newsletter", False))
        rev_sh = bool(row.get("Revise Short", False))
        if not (rev_nl or rev_sh):
            continue
        job_id = str(row.get("ID", "")).strip()
        feedback = str(row.get("Feedback", "")).strip()
        if not job_id or not feedback:
            continue
        res = run_revision(
            job_id=job_id,
            feedback=feedback,
            revise_newsletter=rev_nl,
            revise_short=rev_sh,
            jobs_root=jobs_root,
            sheet_client=sheet_client,
            sync_sheet=True,
        )
        results.append(res)
    return results
