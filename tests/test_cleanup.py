"""Tests for automated version & storage retention cleanup (local + Google Drive)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.cleanup import prune_drive_doc_versions, prune_local_versions
from marginnotes.docs_sync import register_job_doc


class _FakeReq:
    def __init__(self, result: dict[str, Any]) -> None:
        self._result = result

    def execute(self) -> dict[str, Any]:
        return self._result


class _FakeFilesAPI:
    def __init__(self) -> None:
        self.moved: list[tuple[str, str]] = []

    def get(self, fileId: str, fields: str = "") -> _FakeReq:  # noqa: N803
        return _FakeReq({"id": fileId, "parents": ["old_parent"]})

    def update(self, fileId: str, addParents: str = "", removeParents: str = "", **_: Any) -> _FakeReq:  # noqa: N803
        self.moved.append((fileId, addParents))
        return _FakeReq({"id": fileId, "parents": [addParents]})


class _FakeDriveService:
    def __init__(self) -> None:
        self.files_api = _FakeFilesAPI()

    def files(self) -> _FakeFilesAPI:
        return self.files_api


def test_prune_local_versions_keeps_latest_and_active_files(tmp_path: Path) -> None:
    jobs.init_job("MN-099", topic="Cleanup Test", jobs_root=tmp_path)
    job_dir = jobs.get_job_dir("MN-099", jobs_root=tmp_path)

    (job_dir / "article.md").write_text("active", encoding="utf-8")
    (job_dir / "article_v1.md").write_text("v1", encoding="utf-8")
    (job_dir / "article_v2.md").write_text("v2", encoding="utf-8")
    (job_dir / "article_v3.md").write_text("v3", encoding="utf-8")

    (job_dir / "short.json").write_text("{}", encoding="utf-8")
    (job_dir / "short_v1.json").write_text("{}", encoding="utf-8")
    (job_dir / "short_v2.json").write_text("{}", encoding="utf-8")

    res = prune_local_versions("MN-099", keep=1, jobs_root=tmp_path)
    assert set(res["removed_files"]) == {"article_v1.md", "article_v2.md", "short_v1.json"}
    assert (job_dir / "article.md").exists()
    assert (job_dir / "article_v3.md").exists()
    assert (job_dir / "short.json").exists()
    assert (job_dir / "short_v2.json").exists()


def test_prune_drive_doc_versions_moves_superseded_docs_to_trash(tmp_path: Path) -> None:
    jobs.init_job("MN-099", topic="Drive Cleanup Test", jobs_root=tmp_path)
    register_job_doc("MN-099", "newsletter", doc_id="nl_1", url="", title="MN-099_Newsletter_v1", version=1, jobs_root=tmp_path)
    register_job_doc("MN-099", "newsletter", doc_id="nl_2", url="", title="MN-099_Newsletter_v2", version=2, jobs_root=tmp_path)
    register_job_doc("MN-099", "short", doc_id="sh_1", url="", title="MN-099_Short_v1", version=1, jobs_root=tmp_path)
    register_job_doc("MN-099", "short", doc_id="sh_2", url="", title="MN-099_Short_v2", version=2, jobs_root=tmp_path)

    fake_svc = _FakeDriveService()
    res = prune_drive_doc_versions(
        "MN-099",
        keep=1,
        jobs_root=tmp_path,
        service=fake_svc,
        trash_folder_id="trash_folder_123",
    )

    assert len(res["pruned_docs"]) == 2
    assert ("nl_1", "trash_folder_123") in fake_svc.files_api.moved
    assert ("sh_1", "trash_folder_123") in fake_svc.files_api.moved

    updated = jobs.load_job("MN-099", jobs_root=tmp_path)
    assert [v["doc_id"] for v in updated["docs"]["newsletter_versions"]] == ["nl_2"]
    assert [v["doc_id"] for v in updated["docs"]["short_versions"]] == ["sh_2"]
