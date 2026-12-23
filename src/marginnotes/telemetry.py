"""Per-stage telemetry logger (timings, token counts, estimated cost, QA metrics) (Step 1.52)."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from marginnotes import jobs


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_telemetry(job_dir: Path) -> dict[str, Any]:
    path = job_dir / "telemetry.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "job_id": job_dir.name,
        "total_runtime_sec": 0.0,
        "total_tokens": 0,
        "est_cost_inr": 0.0,
        "qa_passed": None,
        "stages": [],
        "updated_at": _utc_now(),
    }


def record_stage_metric(
    job_id: str,
    stage: str,
    *,
    runtime_sec: float,
    status: str = "done",
    tokens: int = 0,
    est_cost_inr: float = 0.0,
    qa_passed: bool | None = None,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Append a stage telemetry sample and roll up totals inside jobs/<id>/telemetry.json."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    job_dir.mkdir(parents=True, exist_ok=True)
    data = load_telemetry(job_dir)

    data["stages"].append(
        {
            "stage": stage,
            "status": status,
            "runtime_sec": round(float(runtime_sec), 3),
            "tokens": int(tokens),
            "est_cost_inr": round(float(est_cost_inr), 2),
            "timestamp": _utc_now(),
        }
    )
    data["total_runtime_sec"] = round(sum(s["runtime_sec"] for s in data["stages"]), 3)
    data["total_tokens"] = sum(s["tokens"] for s in data["stages"])
    data["est_cost_inr"] = round(sum(s["est_cost_inr"] for s in data["stages"]), 2)
    if qa_passed is not None:
        data["qa_passed"] = bool(qa_passed)
    data["updated_at"] = _utc_now()

    (job_dir / "telemetry.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


@contextmanager
def track_stage(job_id: str, stage: str, *, jobs_root: Path | None = None) -> Iterator[dict[str, Any]]:
    """Context manager measuring wall-clock duration for a pipeline stage."""
    t0 = time.perf_counter()
    bag: dict[str, Any] = {"tokens": 0, "est_cost_inr": 0.0, "qa_passed": None}
    status = "done"
    try:
        yield bag
    except Exception:
        status = "failed"
        raise
    finally:
        elapsed = time.perf_counter() - t0
        record_stage_metric(
            job_id,
            stage,
            runtime_sec=elapsed,
            status=status,
            tokens=int(bag.get("tokens", 0)),
            est_cost_inr=float(bag.get("est_cost_inr", 0.0)),
            qa_passed=bag.get("qa_passed"),
            jobs_root=jobs_root,
        )
