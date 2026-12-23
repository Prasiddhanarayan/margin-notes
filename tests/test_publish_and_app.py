"""Tests for site_builder, YouTube payload, emailer, two-gate publish, Desktop App, and CLI (Steps 1.64 & 1.71)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marginnotes import cli, jobs
from marginnotes.app import app
from marginnotes.email_newsletter import send_newsletter_to_subscribers
from marginnotes.models import Scene, ShortScript
from marginnotes.publish import ApprovalGateError, publish_job
from marginnotes.publish_youtube import build_youtube_payload
from marginnotes.site_builder import build_site_for_job


def _setup_publishable_job(tmp_path: Path, job_id: str = "MN-101") -> Path:
    jobs.init_job(job_id, topic="Incentives Behind Free Cloud Tiers", angle="Lock-in economics", jobs_root=tmp_path)
    job_dir = tmp_path / job_id
    (job_dir / "article.md").write_text(
        "# Incentives Behind Free Cloud Tiers\n\nFree tiers act as switching-cost funnels.\n",
        encoding="utf-8",
    )
    script = ShortScript(
        job_id=job_id,
        title="Why Free Cloud Tiers Exist",
        hook="Free cloud tiers are switching-cost engines.",
        realistic_ai_visuals=True,
        scenes=[
            Scene(scene_id=1, narration="Scene one text here.", on_screen_text="FREE TIER TRAP"),
            Scene(scene_id=2, narration="Scene two text here.", on_screen_text="SWITCHING COSTS"),
            Scene(scene_id=3, narration="Read the full issue.", on_screen_text="LINK IN BIO"),
        ],
    )
    (job_dir / "short.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    (job_dir / "short.mp4").write_bytes(b"fake-mp4-bytes-for-dry-run")
    (job_dir / "rights_log.json").write_text(
        json.dumps({"realistic_ai": True, "contains_synthetic_media": True, "assets": []}),
        encoding="utf-8",
    )
    return job_dir


def test_site_builder_and_rss(tmp_path: Path) -> None:
    jobs_root = tmp_path / "jobs"
    site_dir = tmp_path / "site"
    _setup_publishable_job(jobs_root)

    built = build_site_for_job(
        "MN-101",
        youtube_url="https://youtube.com/shorts/abc123",
        jobs_root=jobs_root,
        site_dir=site_dir,
        base_url="https://example.github.io/margin-notes",
    )
    assert Path(built["local_path"]).exists()
    assert (site_dir / "index.html").exists()
    assert (site_dir / "feed.xml").exists()
    assert "https://youtube.com/shorts/abc123" in Path(built["local_path"]).read_text(encoding="utf-8")
    assert "<rss version=\"2.0\">" in (site_dir / "feed.xml").read_text(encoding="utf-8")


def test_youtube_payload_private_and_synthetic_flag(tmp_path: Path) -> None:
    _setup_publishable_job(tmp_path)
    payload = build_youtube_payload("MN-101", newsletter_url="https://example.com/issue", jobs_root=tmp_path)
    assert payload["status"]["privacyStatus"] == "private"
    assert payload["status"]["containsSyntheticMedia"] is True
    assert "AI Disclosure:" in payload["snippet"]["description"]
    assert "https://example.com/issue" in payload["snippet"]["description"]


def test_two_gate_publish_blocks_without_approval_and_allows_independent_gates(tmp_path: Path) -> None:
    jobs_root = tmp_path / "jobs"
    site_dir = tmp_path / "site"
    _setup_publishable_job(jobs_root)

    # Blocked when both checkboxes are False
    with pytest.raises(ApprovalGateError):
        publish_job(
            "MN-101",
            topic_row={"ID": "MN-101", "Approve Newsletter": False, "Approve Short": False},
            dry_run=True,
            jobs_root=jobs_root,
            site_dir=site_dir,
        )

    # Independent approval: Newsletter only
    res_nl = publish_job(
        "MN-101",
        topic_row={"ID": "MN-101", "Approve Newsletter": True, "Approve Short": False},
        dry_run=True,
        jobs_root=jobs_root,
        site_dir=site_dir,
    )
    assert res_nl["newsletter_url"].endswith("/index.html")
    assert res_nl["youtube_url"] == ""

    # Both approved (dry run)
    res_both = publish_job(
        "MN-101",
        topic_row={"ID": "MN-101", "Approve Newsletter": True, "Approve Short": True},
        dry_run=True,
        jobs_root=jobs_root,
        site_dir=site_dir,
    )
    assert "DRY_RUN_MN-101" in res_both["youtube_url"]
    assert res_both["email_result"]["dry_run"] is True


def test_email_newsletter_dry_run() -> None:
    res = send_newsletter_to_subscribers(
        title="Test Issue",
        body_html="<p>Hello world</p>",
        newsletter_url="https://example.com/issue",
        subscribers=[{"Email": "reader@example.com", "Active": True}],
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert res["recipient_count"] == 1


def test_desktop_web_app_routes() -> None:
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "Margin Notes" in r_home.text


def test_cli_dry_run_and_friendly_errors(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["run", "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"dry_run": true' in out

    # Missing job returns friendly non-zero exit code without traceback
    rc_err = cli.main(["research", "--job", "NON_EXISTENT_JOB_999"])
    assert rc_err == 2
    err = capsys.readouterr().err
    assert "[Missing File]" in err
