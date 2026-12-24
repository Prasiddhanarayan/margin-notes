"""Gate 1 & Gate 2 human-in-the-loop revision loop (Step 1.29).

Supports three seamless editing flows:
1. Live edits directly in the Newsletter and/or Short Script Google Docs (or local
   `article.md` / `short.json`), triggered by setting `Status = Revise` or ticking
   `Revise Newsletter` / `Revise Short` in the Control Panel Sheet (with or without
   extra text in `Feedback`).
2. AI-assisted revisions when `Feedback` is provided (always pulling any live Google Doc
   edits first so manual changes are never lost).
3. Direct triggers from the Desktop Web App or CLI (`marginnotes revise`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.docs_sync import pull_newsletter_doc, pull_short_doc
from marginnotes.draft_newsletter import draft_newsletter
from marginnotes.draft_short import draft_short
from marginnotes.factcheck import run_factcheck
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
    feedback: str = "",
    *,
    revise_newsletter: bool = True,
    revise_short: bool = True,
    pull_from_docs: bool = True,
    run_post_factcheck: bool = True,
    jobs_root: Path | None = None,
    sheet_client: ControlPanelClient | None = None,
    sync_sheet: bool = True,
    drive_service: Any | None = None,
) -> dict[str, Any]:
    """Pull live Google Doc edits, optionally apply AI feedback, re-run fact-check, and sync Sheet."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    docs_block = job_data.get("docs", {})
    clean_feedback = feedback.strip()

    result: dict[str, Any] = {
        "job_id": job_id,
        "revised": [],
        "pulled_docs": {},
    }

    # 1. Always pull live edits from Google Docs first so author changes are preserved
    if pull_from_docs:
        if revise_newsletter and docs_block.get("newsletter", {}).get("doc_id"):
            try:
                pulled_nl = pull_newsletter_doc(job_id, jobs_root=jobs_root, service=drive_service)
                result["pulled_docs"]["newsletter"] = pulled_nl
                if pulled_nl.get("changed"):
                    result["newsletter_version"] = pulled_nl["version"]
                    if "newsletter" not in result["revised"]:
                        result["revised"].append("newsletter")
            except Exception as exc:
                result["pulled_docs"]["newsletter_error"] = str(exc)

        if revise_short and docs_block.get("short", {}).get("doc_id"):
            try:
                pulled_sh = pull_short_doc(job_id, jobs_root=jobs_root, service=drive_service)
                result["pulled_docs"]["short"] = pulled_sh
                if pulled_sh.get("changed"):
                    result["short_version"] = pulled_sh["version"]
                    if "short" not in result["revised"]:
                        result["revised"].append("short")
            except Exception as exc:
                result["pulled_docs"]["short_error"] = str(exc)

    # 2. If explicit AI feedback was provided, run Gemini revision on top of the latest text
    if clean_feedback:
        if revise_newsletter:
            archive_existing_draft(job_dir, "article.md", "article_v", ".md")
            nl = draft_newsletter(
                job_id,
                feedback=clean_feedback,
                jobs_root=jobs_root,
                sheet_client=sheet_client,
                sync_sheet=sync_sheet,
                force=True,
            )
            result["newsletter_version"] = nl.version
            if "newsletter" not in result["revised"]:
                result["revised"].append("newsletter")

        if revise_short and (job_dir / "article.md").exists():
            archive_existing_draft(job_dir, "short.json", "short_v", ".json")
            sh = draft_short(
                job_id,
                feedback=clean_feedback,
                jobs_root=jobs_root,
                force=True,
            )
            result["short_version"] = sh.version
            if "short" not in result["revised"]:
                result["revised"].append("short")
    elif not result["revised"]:
        # No feedback AND no Google Doc change detected — still ensure downstream picks up any local .md/.json edits
        if revise_newsletter and (job_dir / "article.md").exists():
            result["revised"].append("newsletter (local)")
        if revise_short and (job_dir / "short.json").exists():
            result["revised"].append("short (local)")

    # 3. Re-run fact-check on the finalized article.md / short.json if sources exist
    if run_post_factcheck and (job_dir / "sources.json").exists() and (job_dir / "article.md").exists():
        try:
            fc = run_factcheck(
                job_id,
                jobs_root=jobs_root,
                sheet_client=sheet_client if sync_sheet else None,
                sync_sheet=sync_sheet,
                force=True,
            )
            result["factcheck_flags"] = fc.flagged_count
        except Exception as exc:
            result["factcheck_error"] = str(exc)

    # 4. Sync finalized status back to Control Panel Sheet
    if sync_sheet:
        client = sheet_client or ControlPanelClient()
        updates: dict[str, Any] = {"Status": "Drafted"}
        if revise_newsletter:
            updates["Revise Newsletter"] = False
        if revise_short:
            updates["Revise Short"] = False
        client.update_topic(job_id, updates)

        if not clean_feedback and result.get("pulled_docs"):
            nl_doc_url = (
                result["pulled_docs"].get("newsletter", {}).get("doc_url")
                or docs_block.get("newsletter", {}).get("url")
                or str(job_dir / "article.md")
            )
            nl_ver = result.get("newsletter_version", docs_block.get("newsletter", {}).get("local_version", 1))
            wc = len((job_dir / "article.md").read_text(encoding="utf-8").split()) if (job_dir / "article.md").exists() else 0
            fc_flags = result.get("factcheck_flags")
            fc_note = f"{fc_flags} flag(s)" if fc_flags is not None else "Pending fact-check"
            client.append_draft(
                job_id=job_id,
                version=f"v{nl_ver} (Doc Sync)",
                newsletter_link=nl_doc_url,
                short_summary=f"Synced live Google Doc edits ({wc} words)",
                factcheck_flags=fc_note,
            )

        msg = (
            f"Revised {', '.join(result['revised'])} with feedback: {clean_feedback[:120]}"
            if clean_feedback
            else f"Synced live Google Doc edits & finalized {', '.join(result['revised'])}"
        )
        client.append_log(
            job_id,
            stage="revise",
            status="done",
            message=msg,
        )

    try:
        from marginnotes.cleanup import prune_job_storage

        result["pruned"] = prune_job_storage(job_id, jobs_root=jobs_root, drive_service=drive_service)
    except Exception:
        pass

    return result


def process_sheet_revisions(
    client: ControlPanelClient | None = None,
    jobs_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Scan Topics tab for any row with Status='Revise' or Revise Newsletter / Revise Short ticked."""
    sheet_client = client or ControlPanelClient()
    results: list[dict[str, Any]] = []
    for row in sheet_client.get_topics():
        status_val = str(row.get("Status", "")).strip().lower()
        status_is_revise = status_val == "revise"
        rev_nl = bool(row.get("Revise Newsletter", False)) or status_is_revise
        rev_sh = bool(row.get("Revise Short", False)) or status_is_revise
        if not (rev_nl or rev_sh):
            continue
        job_id = str(row.get("ID", "")).strip()
        feedback = str(row.get("Feedback", "")).strip()
        if not job_id:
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
