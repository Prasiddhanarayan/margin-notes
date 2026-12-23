"""Unit tests for src/marginnotes/jobs.py (Step 1.17)."""

from __future__ import annotations

from pathlib import Path

import pytest

from marginnotes import jobs


def test_init_and_load_job(tmp_path: Path) -> None:
    created = jobs.init_job("MN-001", topic="UPI Unit Economics", angle="Incentives", jobs_root=tmp_path)
    assert created["job_id"] == "MN-001"
    assert created["topic"] == "UPI Unit Economics"
    assert created["status"] == "Selected"
    assert (tmp_path / "MN-001" / "job.json").exists()

    # Re-initializing returns existing record without wiping fields
    reloaded = jobs.init_job("MN-001", topic="Different", jobs_root=tmp_path)
    assert reloaded["topic"] == "UPI Unit Economics"


def test_stage_skipping_when_input_unchanged(tmp_path: Path) -> None:
    jobs.init_job("MN-002", topic="Cloud GPUs", jobs_root=tmp_path)
    payload = {"topic": "Cloud GPUs", "sources": ["https://example.com/a"]}

    assert jobs.should_run_stage("MN-002", "research", payload, jobs_root=tmp_path) is True

    jobs.mark_stage_done(
        "MN-002",
        "research",
        payload,
        artifacts=["sources.json"],
        jobs_root=tmp_path,
    )
    assert jobs.should_run_stage("MN-002", "research", payload, jobs_root=tmp_path) is False

    # Key order in dict must not change hash
    reordered = {"sources": ["https://example.com/a"], "topic": "Cloud GPUs"}
    assert jobs.should_run_stage("MN-002", "research", reordered, jobs_root=tmp_path) is False


def test_stage_reruns_when_input_changes(tmp_path: Path) -> None:
    jobs.init_job("MN-003", topic="Semiconductors", jobs_root=tmp_path)
    jobs.mark_stage_done("MN-003", "draft", {"version": 1, "feedback": ""}, jobs_root=tmp_path)

    assert jobs.should_run_stage("MN-003", "draft", {"version": 1, "feedback": ""}, jobs_root=tmp_path) is False
    assert jobs.should_run_stage("MN-003", "draft", {"version": 2, "feedback": "Tighten hook"}, jobs_root=tmp_path) is True


def test_mark_stage_failed_forces_rerun(tmp_path: Path) -> None:
    jobs.init_job("MN-004", topic="Quick Commerce", jobs_root=tmp_path)
    payload = {"topic": "Quick Commerce"}
    jobs.mark_stage_failed("MN-004", "research", "HTTP 503", input_payload=payload, jobs_root=tmp_path)

    data = jobs.load_job("MN-004", jobs_root=tmp_path)
    assert data["stages"]["research"]["status"] == "failed"
    assert "HTTP 503" in data["stages"]["research"]["error"]
    assert jobs.should_run_stage("MN-004", "research", payload, jobs_root=tmp_path) is True


def test_update_job_status_and_missing_job(tmp_path: Path) -> None:
    jobs.init_job("MN-005", topic="AI Regulation", jobs_root=tmp_path)
    updated = jobs.update_job_status("MN-005", "Drafted", jobs_root=tmp_path)
    assert updated["status"] == "Drafted"

    with pytest.raises(FileNotFoundError):
        jobs.load_job("MN-999", jobs_root=tmp_path)
