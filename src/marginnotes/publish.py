"""Two-Gate Approval Check & unified publisher (GitHub Pages + YouTube + Email) (Step 1.59)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.email_newsletter import send_newsletter_to_subscribers
from marginnotes.publish_youtube import upload_short_to_youtube
from marginnotes.sheets import ControlPanelClient
from marginnotes.site_builder import publish_newsletter


class ApprovalGateError(PermissionError):
    """Raised when attempting to publish before Gate 2 Approve checkboxes are ticked."""


def check_gate2_approvals(topic_row: dict[str, Any]) -> dict[str, bool]:
    """Read independent Gate 2 Approve Newsletter and Approve Short checkboxes."""
    return {
        "approve_newsletter": bool(topic_row.get("Approve Newsletter", False)),
        "approve_short": bool(topic_row.get("Approve Short", False)),
    }


def publish_job(
    job_id: str,
    *,
    topic_row: dict[str, Any] | None = None,
    sheet_client: ControlPanelClient | None = None,
    dry_run: bool = False,
    jobs_root: Path | None = None,
    site_dir: Path | None = None,
    push_site: bool = True,
) -> dict[str, Any]:
    """Enforce Gate 2 approvals and publish approved channels (Pages, YouTube, Email)."""
    client = sheet_client or (None if topic_row is not None else ControlPanelClient())
    if topic_row is None:
        assert client is not None
        matches = [r for r in client.get_topics() if str(r.get("ID", "")).strip() == job_id]
        if not matches:
            raise LookupError(f"Job {job_id} not found in Control Panel Topics tab.")
        topic_row = matches[0]

    gates = check_gate2_approvals(topic_row)
    if not gates["approve_newsletter"] and not gates["approve_short"]:
        raise ApprovalGateError(
            f"Gate 2 blocked for {job_id}: tick 'Approve Newsletter' and/or 'Approve Short' "
            "in the Control Panel Sheet (or Desktop Web App) before publishing."
        )

    result: dict[str, Any] = {
        "job_id": job_id,
        "dry_run": dry_run,
        "gates": gates,
        "newsletter_url": str(topic_row.get("Newsletter URL", "")),
        "youtube_url": str(topic_row.get("YouTube URL", "")),
        "email_result": None,
    }

    built_site: dict[str, Any] | None = None

    # 1. Newsletter publish (initial build so YouTube description gets the exact URL)
    if gates["approve_newsletter"]:
        built_site = publish_newsletter(
            job_id,
            youtube_url=result["youtube_url"],
            dry_run=dry_run,
            push=push_site and not gates["approve_short"],
            jobs_root=jobs_root,
            site_dir=site_dir,
        )
        result["newsletter_url"] = built_site["live_url"]

    # 2. YouTube Short upload (private by default with containsSyntheticMedia)
    if gates["approve_short"]:
        yt = upload_short_to_youtube(
            job_id,
            newsletter_url=result["newsletter_url"],
            privacy_status="private",
            dry_run=dry_run,
            jobs_root=jobs_root,
        )
        result["youtube_url"] = yt["youtube_url"]
        result["youtube_detail"] = yt

    # 3. Rebuild & push site once YouTube URL is known so essay links its companion Short
    if gates["approve_newsletter"]:
        built_site = publish_newsletter(
            job_id,
            youtube_url=result["youtube_url"],
            dry_run=dry_run,
            push=push_site,
            jobs_root=jobs_root,
            site_dir=site_dir,
        )
        result["newsletter_url"] = built_site["live_url"]

        # 4. Auto-email formatted newsletter to saved subscribers
        subscribers = client.get_subscribers(active_only=True) if client else []
        result["email_result"] = send_newsletter_to_subscribers(
            title=built_site["title"],
            body_html=built_site["body_html"],
            newsletter_url=result["newsletter_url"],
            youtube_url=result["youtube_url"],
            subscribers=subscribers,
            dry_run=dry_run,
        )

    # 5. Write URLs and Published status back to Control Panel Sheet & job.json
    if not dry_run:
        jobs.update_job_status(job_id, "Published", jobs_root=jobs_root)
        if client:
            updates: dict[str, Any] = {"Status": "Published"}
            if result["newsletter_url"]:
                updates["Newsletter URL"] = result["newsletter_url"]
            if result["youtube_url"]:
                updates["YouTube URL"] = result["youtube_url"]
            client.update_topic(job_id, updates)
            client.append_log(
                job_id,
                stage="publish",
                status="done",
                message=f"Published NL={bool(gates['approve_newsletter'])}, YT={bool(gates['approve_short'])}",
            )

    return result
