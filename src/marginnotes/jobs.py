"""Job state manager for Margin Notes (jobs/<job_id>/job.json).

Tracks per-stage execution status (pending, done, failed), timestamps,
produced artifact paths, and SHA-256 input hashes so completed stages
skip automatically unless their inputs change.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from marginnotes.config import REPO_ROOT

DEFAULT_JOBS_ROOT = REPO_ROOT / "jobs"

VALID_STAGE_STATUSES = {"pending", "done", "failed"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_input_hash(input_payload: Any) -> str:
    """Return a deterministic SHA-256 hex digest for any JSON-serializable payload."""
    canonical = json.dumps(
        input_payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_job_dir(job_id: str, jobs_root: Path | None = None) -> Path:
    """Return the directory path for a given job_id."""
    root = jobs_root if jobs_root is not None else DEFAULT_JOBS_ROOT
    return Path(root) / job_id


def get_job_file(job_id: str, jobs_root: Path | None = None) -> Path:
    """Return the path to jobs/<job_id>/job.json."""
    return get_job_dir(job_id, jobs_root=jobs_root) / "job.json"


def save_job(job_data: dict[str, Any], jobs_root: Path | None = None) -> Path:
    """Atomically persist job_data to jobs/<job_id>/job.json."""
    job_id = str(job_data["job_id"])
    job_dir = get_job_dir(job_id, jobs_root=jobs_root)
    job_dir.mkdir(parents=True, exist_ok=True)
    job_data["updated_at"] = _utc_now()

    target = job_dir / "job.json"
    tmp_path = job_dir / f".job.{os.getpid()}.tmp"
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(job_data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp_path, target)
    return target


def init_job(
    job_id: str,
    topic: str = "",
    angle: str = "",
    status: str = "Selected",
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Create jobs/<job_id>/job.json if it does not exist, or load existing."""
    job_file = get_job_file(job_id, jobs_root=jobs_root)
    if job_file.exists():
        return load_job(job_id, jobs_root=jobs_root)

    now = _utc_now()
    job_data: dict[str, Any] = {
        "job_id": job_id,
        "topic": topic,
        "angle": angle,
        "status": status,
        "created_at": now,
        "updated_at": now,
        "stages": {},
    }
    save_job(job_data, jobs_root=jobs_root)
    return job_data


def load_job(job_id: str, jobs_root: Path | None = None) -> dict[str, Any]:
    """Load an existing job.json (raises FileNotFoundError if missing)."""
    job_file = get_job_file(job_id, jobs_root=jobs_root)
    with job_file.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def update_job_status(
    job_id: str,
    status: str,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Update the high-level pipeline status of a job."""
    job_data = load_job(job_id, jobs_root=jobs_root)
    job_data["status"] = status
    save_job(job_data, jobs_root=jobs_root)
    return job_data


def should_run_stage(
    job_id: str,
    stage: str,
    input_payload: Any,
    jobs_root: Path | None = None,
) -> bool:
    """Return False if stage is already 'done' with an identical input hash."""
    job_file = get_job_file(job_id, jobs_root=jobs_root)
    if not job_file.exists():
        return True

    job_data = load_job(job_id, jobs_root=jobs_root)
    stage_rec = job_data.get("stages", {}).get(stage)
    if not stage_rec:
        return True
    if stage_rec.get("status") != "done":
        return True

    expected_hash = compute_input_hash(input_payload)
    return stage_rec.get("input_hash") != expected_hash


def mark_stage_done(
    job_id: str,
    stage: str,
    input_payload: Any,
    artifacts: list[str] | dict[str, str] | None = None,
    metadata: dict[str, Any] | None = None,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Record a stage as 'done' with its input hash, artifacts, and timestamp."""
    job_data = init_job(job_id, jobs_root=jobs_root)
    job_data.setdefault("stages", {})[stage] = {
        "status": "done",
        "input_hash": compute_input_hash(input_payload),
        "artifacts": artifacts if artifacts is not None else [],
        "metadata": metadata if metadata is not None else {},
        "updated_at": _utc_now(),
        "error": None,
    }
    save_job(job_data, jobs_root=jobs_root)
    return job_data


def mark_stage_failed(
    job_id: str,
    stage: str,
    error: str,
    input_payload: Any | None = None,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Record a stage as 'failed' with error details and timestamp."""
    job_data = init_job(job_id, jobs_root=jobs_root)
    stage_rec: dict[str, Any] = {
        "status": "failed",
        "input_hash": compute_input_hash(input_payload) if input_payload is not None else None,
        "artifacts": [],
        "metadata": {},
        "updated_at": _utc_now(),
        "error": str(error),
    }
    job_data.setdefault("stages", {})[stage] = stage_rec
    save_job(job_data, jobs_root=jobs_root)
    return job_data
