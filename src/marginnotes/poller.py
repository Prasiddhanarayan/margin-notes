"""Human-triggered job poller for Topics marked Status=Selected (Step 1.20)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.sheets import ControlPanelClient
from marginnotes.suggest_topics import next_topic_id


def parse_sources(raw_sources: str) -> list[str]:
    """Split newline/comma-separated source URLs cleanly."""
    urls: list[str] = []
    for chunk in str(raw_sources or "").replace(",", "\n").splitlines():
        cleaned = chunk.strip()
        if cleaned:
            urls.append(cleaned)
    return urls


def poll_selected_topics(
    client: ControlPanelClient | None = None,
    jobs_root: Path | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Pick up every Topics row where Status == 'Selected' and initialize its job workspace."""
    sheet_client = client or ControlPanelClient()
    all_topics = sheet_client.get_topics()
    selected = [r for r in all_topics if str(r.get("Status", "")).strip().lower() == "selected"]

    initialized: list[dict[str, Any]] = []
    running = list(all_topics)

    for row in selected:
        topic = str(row.get("Topic", "")).strip()
        if not topic:
            continue

        job_id = str(row.get("ID", "")).strip()
        assigned_new_id = False
        if not job_id:
            job_id = next_topic_id(running)
            assigned_new_id = True
            running.append({"ID": job_id, "Topic": topic})

        angle = str(row.get("Angle", "")).strip()
        sources = parse_sources(str(row.get("Sources", "")))

        if dry_run:
            initialized.append(
                {"job_id": job_id, "topic": topic, "angle": angle, "sources": sources, "status": "In Progress"}
            )
            continue

        job_data = jobs.init_job(
            job_id=job_id,
            topic=topic,
            angle=angle,
            status="In Progress",
            jobs_root=jobs_root,
        )
        job_data["sources"] = sources
        job_data["status"] = "In Progress"
        jobs.save_job(job_data, jobs_root=jobs_root)

        if assigned_new_id:
            # Update the blank ID cell directly by sheet row number before updating by ID
            import gspread

            sheet_client._update_cells(
                "Topics",
                [gspread.Cell(row=int(row["_row"]), col=1, value=job_id)],
            )

        sheet_client.update_topic(job_id, {"Status": "In Progress"})
        sheet_client.append_log(job_id, stage="poller", status="done", message=f"Initialized job for: {topic}")
        initialized.append(job_data)

    return initialized


def main() -> None:
    picked = poll_selected_topics()
    print(f"Picked up {len(picked)} Selected topic(s).")
    for item in picked:
        print(f"  {item['job_id']}: {item['topic']}")


if __name__ == "__main__":
    main()
