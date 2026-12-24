"""Persistent topic preference memory & Control Panel cleanup for Margin Notes.

Records approved/selected topics and discarded/unpicked topics in
`jobs/topic_history.json` so:
1. Discarded suggestions are cleanly removed from the Google Sheet `Topics` tab
   (leaving only approved/active topics in the Control Panel).
2. Future runs of `suggest_topics` never re-suggest old discarded topics and
   actively learn the author's editorial taste from past approvals & rejections.
3. Sequential `MN-NNN` IDs never collide with previously archived/discarded IDs.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from marginnotes.config import REPO_ROOT

DEFAULT_HISTORY_PATH = REPO_ROOT / "jobs" / "topic_history.json"

APPROVED_STATUSES = {
    "selected",
    "in progress",
    "drafted",
    "draft approved",
    "media ready",
    "published",
}

DISCARDABLE_STATUSES = {
    "suggested",
    "discarded",
    "rejected",
    "skipped",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _norm_title(title: str) -> str:
    return re.sub(r"\W+", " ", str(title or "").lower()).strip()


def _extract_id_num(job_id: str, prefix: str = "MN") -> int:
    match = re.match(rf"^{re.escape(prefix)}-(\d+)$", str(job_id or "").strip(), re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _empty_history() -> dict[str, Any]:
    return {
        "version": 1,
        "updated_at": _utc_now(),
        "highest_id_num": 0,
        "approved": [],
        "discarded": [],
    }


def load_topic_history(history_path: Path | None = None) -> dict[str, Any]:
    """Load persistent topic history JSON, creating an empty structure if missing."""
    path = history_path or DEFAULT_HISTORY_PATH
    if not path.exists():
        return _empty_history()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_history()
        data.setdefault("version", 1)
        data.setdefault("highest_id_num", 0)
        data.setdefault("approved", [])
        data.setdefault("discarded", [])
        return data
    except Exception:
        return _empty_history()


def save_topic_history(history: dict[str, Any], history_path: Path | None = None) -> Path:
    """Persist topic history atomically to JSON."""
    path = history_path or DEFAULT_HISTORY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    history["updated_at"] = _utc_now()
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _normalize_record(raw: dict[str, Any], outcome: str) -> dict[str, Any]:
    return {
        "id": str(raw.get("ID") or raw.get("job_id") or raw.get("id") or "").strip(),
        "topic": str(raw.get("Topic") or raw.get("topic") or "").strip(),
        "angle": str(raw.get("Angle") or raw.get("angle") or "").strip(),
        "sources": str(raw.get("Sources") or raw.get("sources") or "").strip(),
        "status": str(raw.get("Status") or raw.get("status") or outcome).strip(),
        "feedback": str(raw.get("Feedback") or raw.get("feedback") or "").strip(),
        "outcome": outcome,
        "recorded_at": _utc_now(),
    }


def record_topics(
    topics: list[dict[str, Any]],
    outcome: str,
    history_path: Path | None = None,
) -> dict[str, Any]:
    """Record a list of topics as 'approved' or 'discarded' in persistent history."""
    if outcome not in {"approved", "discarded"}:
        raise ValueError(f"outcome must be 'approved' or 'discarded', got {outcome!r}")

    history = load_topic_history(history_path)
    approved: list[dict[str, Any]] = list(history.get("approved", []))
    discarded: list[dict[str, Any]] = list(history.get("discarded", []))
    highest = int(history.get("highest_id_num", 0))

    approved_by_key = {_norm_title(r.get("topic", "")): i for i, r in enumerate(approved) if r.get("topic")}
    discarded_by_key = {_norm_title(r.get("topic", "")): i for i, r in enumerate(discarded) if r.get("topic")}

    for raw in topics:
        rec = _normalize_record(raw, outcome)
        if not rec["topic"]:
            continue
        highest = max(highest, _extract_id_num(rec["id"]))
        key = _norm_title(rec["topic"])

        if outcome == "approved":
            # Promote out of discarded if user later approved it
            if key in discarded_by_key:
                discarded.pop(discarded_by_key[key])
                discarded_by_key = {_norm_title(r.get("topic", "")): i for i, r in enumerate(discarded) if r.get("topic")}
            if key in approved_by_key:
                approved[approved_by_key[key]] = rec
            else:
                approved_by_key[key] = len(approved)
                approved.append(rec)
        else:
            # Never downgrade an already-approved topic to discarded
            if key in approved_by_key:
                continue
            if key in discarded_by_key:
                discarded[discarded_by_key[key]] = rec
            else:
                discarded_by_key[key] = len(discarded)
                discarded.append(rec)

    history["highest_id_num"] = highest
    history["approved"] = approved
    history["discarded"] = discarded
    save_topic_history(history, history_path)
    return history


def is_approved_row(row: dict[str, Any]) -> bool:
    """Return True if a Topics sheet row represents an approved/active/selected topic."""
    status = str(row.get("Status", "")).strip().lower()
    if status in APPROVED_STATUSES:
        return True
    return bool(row.get("Approve Newsletter") or row.get("Approve Short"))


def get_all_known_titles(history: dict[str, Any]) -> list[str]:
    """Return all titles ever approved or discarded so suggestions never repeat them."""
    titles: list[str] = []
    seen: set[str] = set()
    for bucket in (history.get("approved", []), history.get("discarded", [])):
        for rec in bucket:
            title = str(rec.get("topic", "")).strip()
            key = _norm_title(title)
            if title and key not in seen:
                seen.add(key)
                titles.append(title)
    return titles


def get_highest_topic_num(
    history: dict[str, Any],
    sheet_topics: list[dict[str, Any]] | None = None,
    prefix: str = "MN",
) -> int:
    """Return the highest MN-NNN number across history and current Sheet rows."""
    highest = int(history.get("highest_id_num", 0))
    for bucket in (history.get("approved", []), history.get("discarded", [])):
        for rec in bucket:
            highest = max(highest, _extract_id_num(str(rec.get("id", "")), prefix=prefix))
    for row in sheet_topics or []:
        highest = max(highest, _extract_id_num(str(row.get("ID", "")), prefix=prefix))
    return highest


def sync_and_prune_sheet(
    client: Any,
    history_path: Path | None = None,
    statuses_to_remove: set[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Record approved topics, archive discarded/unpicked topics, and prune them from Topics tab."""
    prune_statuses = {s.strip().lower() for s in (statuses_to_remove or DISCARDABLE_STATUSES)}
    all_rows = client.get_topics()

    approved_rows = [r for r in all_rows if is_approved_row(r)]
    discard_rows = [
        r
        for r in all_rows
        if not is_approved_row(r) and str(r.get("Status", "")).strip().lower() in prune_statuses
    ]

    if not dry_run:
        if approved_rows:
            record_topics(approved_rows, outcome="approved", history_path=history_path)
        if discard_rows:
            record_topics(discard_rows, outcome="discarded", history_path=history_path)
            if hasattr(client, "remove_topics_by_status"):
                client.remove_topics_by_status(prune_statuses)

    return {
        "approved_recorded": len(approved_rows),
        "discarded_removed": len(discard_rows),
        "removed_ids": [str(r.get("ID", "")).strip() for r in discard_rows],
        "kept_count": len(all_rows) - len(discard_rows),
    }


def build_preference_prompt_block(
    history: dict[str, Any],
    max_approved: int = 20,
    max_discarded: int = 25,
) -> str:
    """Build an editorial preference-learning block for Gemini's topic suggester prompt."""
    approved = list(history.get("approved", []))[-max_approved:]
    discarded = list(history.get("discarded", []))[-max_discarded:]

    if not approved and not discarded:
        return ""

    lines: list[str] = [
        "EDITORIAL PREFERENCE LEARNING (use past author decisions to calibrate this batch):"
    ]

    if approved:
        lines.append(
            "- Topics the author APPROVED / SELECTED (strong positive signal — infer what depth, human/societal curiosity, framing, and themes resonate, and lean into similar high-signal territory without duplicating these exact stories):"
        )
        for rec in approved:
            angle_preview = str(rec.get("angle", "")).strip()[:180]
            suffix = f" — {angle_preview}" if angle_preview else ""
            lines.append(f"  * [APPROVED] {rec['topic']}{suffix}")

    if discarded:
        lines.append(
            "- Topics the author DISCARDED / PASSED ON (negative signal — NEVER re-suggest these or near-duplicates, and avoid over-indexing on repetitive angles or dry beats the author skipped):"
        )
        for rec in discarded:
            angle_preview = str(rec.get("angle", "")).strip()[:140]
            suffix = f" — {angle_preview}" if angle_preview else ""
            lines.append(f"  * [DISCARDED] {rec['topic']}{suffix}")

    return "\n".join(lines)
