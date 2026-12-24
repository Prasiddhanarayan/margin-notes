"""Tests for two-way Google Docs sync (article.md and short.json round-trip & versioning)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.docs_sync import (
    clean_exported_markdown,
    markdown_to_short_script,
    pull_newsletter_doc,
    pull_short_doc,
    register_job_doc,
    short_script_to_markdown,
)
from marginnotes.models import ChartSpec, Scene, ShortScript


class _FakeExportRequest:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def execute(self) -> bytes:
        return self._payload


class _FakeFilesAPI:
    def __init__(self, docs: dict[str, str]) -> None:
        self._docs = docs

    def export(self, fileId: str, mimeType: str) -> _FakeExportRequest:  # noqa: N803
        return _FakeExportRequest(self._docs[fileId].encode("utf-8"))


class _FakeDriveService:
    def __init__(self, docs: dict[str, str]) -> None:
        self._files = _FakeFilesAPI(docs)

    def files(self) -> _FakeFilesAPI:
        return self._files


def test_clean_exported_markdown_restores_visual_markers() -> None:
    raw = "# Title\n\n\\<!-- VISUAL:slot_1 --\\>\n\nBody with \\[label\\](ref)\n\n\n\nEnd"
    cleaned = clean_exported_markdown(raw)
    assert "<!-- VISUAL:slot_1 -->" in cleaned
    assert "[label](ref)" in cleaned
    assert "\n\n\n" not in cleaned


def test_short_script_markdown_roundtrip() -> None:
    script = ShortScript(
        job_id="MN-099",
        title="Why Public Trust Breaks Down",
        hook="Why are Indian homes spotless while streets are neglected?",
        cta="Read the full issue in the description.",
        realistic_ai_visuals=True,
        version=1,
        scenes=[
            Scene(
                scene_id=1,
                narration="Walk into almost any Indian home and it is spotless. Step outside and the street tells another story.",
                on_screen_text="Spotless Homes, Messy Streets",
                visual_type="ai_animated",
                visual_prompt="Split vertical frame of warm Indian living room and busy Delhi street",
                sfx="whoosh",
                estimated_sec=8.5,
            ),
            Scene(
                scene_id=2,
                narration="Sociologists call this a low-trust equilibrium where care stops at the family gate.",
                on_screen_text="Low-Trust Equilibrium",
                visual_type="chart",
                visual_prompt="Clean vertical comparison bar chart",
                sfx="chart_tick",
                chart_spec=ChartSpec(
                    title="Trust Index",
                    x_label="Group",
                    y_label="Score",
                    labels=["Family", "Strangers"],
                    values=[92.0, 28.0],
                    source_url="",
                    chart_type="bar",
                ),
                estimated_sec=9.0,
            ),
            Scene(
                scene_id=3,
                narration="The fix is not more moral lectures. It is designing streets and transit that reward cooperation.",
                on_screen_text="Design Over Lectures",
                visual_type="ai_image",
                visual_prompt="Clean modern metro station queue in India",
                sfx="ding",
                estimated_sec=7.5,
            ),
        ],
    )

    md = short_script_to_markdown(script)
    parsed = markdown_to_short_script(md, fallback_job_id="MN-099", fallback_version=1)

    assert parsed.job_id == script.job_id
    assert parsed.title == script.title
    assert parsed.hook == script.hook
    assert parsed.cta == script.cta
    assert parsed.realistic_ai_visuals is True
    assert len(parsed.scenes) == 3
    assert parsed.scenes[0].visual_type == "ai_animated"
    assert parsed.scenes[1].chart_spec is not None
    assert parsed.scenes[1].chart_spec.values == [92.0, 28.0]
    assert parsed.scenes[2].sfx == "ding"


def test_pull_newsletter_and_short_docs_archive_and_update(tmp_path: Path) -> None:
    jobs.init_job("MN-099", topic="Test Topic", jobs_root=tmp_path)
    job_dir = jobs.get_job_dir("MN-099", jobs_root=tmp_path)
    (job_dir / "article.md").write_text("# Old Title\n\nOld body.\n", encoding="utf-8")
    (job_dir / "article_v1.md").write_text("# Old Title\n\nOld body.\n", encoding="utf-8")

    orig_short = ShortScript(
        job_id="MN-099",
        title="Old Short",
        hook="Old hook",
        scenes=[
            Scene(scene_id=1, narration="Scene one narration text.", on_screen_text="One"),
            Scene(scene_id=2, narration="Scene two narration text.", on_screen_text="Two"),
            Scene(scene_id=3, narration="Scene three narration text.", on_screen_text="Three"),
        ],
    )
    (job_dir / "short.json").write_text(orig_short.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (job_dir / "short_v1.json").write_text(orig_short.model_dump_json(indent=2) + "\n", encoding="utf-8")

    register_job_doc(
        "MN-099",
        "newsletter",
        doc_id="doc_nl_1",
        url="",
        title="MN-099_Newsletter_v1",
        version=1,
        jobs_root=tmp_path,
    )
    register_job_doc(
        "MN-099",
        "short",
        doc_id="doc_sh_1",
        url="",
        title="MN-099_Short_v1",
        version=1,
        jobs_root=tmp_path,
    )

    edited_short_md = short_script_to_markdown(orig_short).replace("Old Short", "Edited Short Title")
    fake_svc: Any = _FakeDriveService(
        {
            "doc_nl_1": "# Edited Title\n\n\\<!-- VISUAL:slot_1 --\\>\n\nUpdated body.\n",
            "doc_sh_1": edited_short_md,
        }
    )

    nl_res = pull_newsletter_doc("MN-099", jobs_root=tmp_path, service=fake_svc)
    sh_res = pull_short_doc("MN-099", jobs_root=tmp_path, service=fake_svc)

    assert nl_res["changed"] is True
    assert nl_res["version"] == 2
    assert "<!-- VISUAL:slot_1 -->" in (job_dir / "article.md").read_text(encoding="utf-8")
    assert (job_dir / "article_v2.md").exists()

    assert sh_res["changed"] is True
    assert sh_res["version"] == 2
    updated_short = ShortScript.model_validate_json((job_dir / "short.json").read_text(encoding="utf-8"))
    assert updated_short.title == "Edited Short Title"
    assert (job_dir / "short_v2.json").exists()
