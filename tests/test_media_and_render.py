"""Tests for captions, charts, visuals, cover, rights, pure-FFmpeg render, QA, and telemetry (Steps 1.64 & 1.71)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from marginnotes import jobs
from marginnotes.captions import generate_captions
from marginnotes.charts import render_animated_chart, render_static_chart
from marginnotes.cover import generate_covers
from marginnotes.models import ChartSpec, Scene, ShortScript
from marginnotes.preview import build_preview_html
from marginnotes.qa import probe_video_streams, run_qa
from marginnotes.render import render_short
from marginnotes.rights import load_rights_log
from marginnotes.telemetry import load_telemetry, track_stage
from marginnotes.visuals import build_job_visuals


def _make_sine_wav(out_wav: Path, duration_sec: float = 1.5) -> None:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(out_wav),
        ],
        capture_output=True,
        check=True,
    )


def test_charts_static_and_animated(tmp_path: Path) -> None:
    spec = ChartSpec(
        title="UPI Monthly Volume",
        x_label="Year",
        y_label="Billions",
        labels=["2022", "2023", "2024"],
        values=[6.2, 10.5, 14.9],
        source_url="https://npci.org.in",
    )
    png = render_static_chart(spec, tmp_path / "chart.png", vertical=True, job_dir=tmp_path)
    assert png.exists() and png.stat().st_size > 1000

    mp4 = render_animated_chart(spec, tmp_path / "chart.mp4", duration_sec=1.0, fps=12, job_dir=tmp_path)
    meta = probe_video_streams(mp4)
    assert meta["width"] == 1080 and meta["height"] == 1920
    assert meta["duration_sec"] >= 0.8

    rights = load_rights_log(tmp_path)
    assert len(rights["assets"]) == 2


def test_end_to_end_media_render_qa_preview_telemetry(tmp_path: Path) -> None:
    job_id = "MN-TEST"
    jobs.init_job(job_id, topic="Why Free Platforms Charge Hidden Tolls", angle="Unit economics", jobs_root=tmp_path)
    job_dir = tmp_path / job_id
    (job_dir / "article.md").write_text("# Hidden Tolls\n\nEvery zero-MDR network shifts cost elsewhere.\n", encoding="utf-8")

    scenes = [
        Scene(scene_id=1, narration="Zero fee payments are never truly free.", on_screen_text="ZERO FEE MYTH", visual_type="ai_image"),
        Scene(
            scene_id=2,
            narration="Volume tripled while interchange margins fell.",
            on_screen_text="VOLUME VS MARGIN",
            visual_type="chart",
            chart_spec=ChartSpec(title="Volume", labels=["2022", "2024"], values=[5.0, 15.0]),
        ),
        Scene(scene_id=3, narration="Read the full Margin Notes issue linked below.", on_screen_text="READ THE ESSAY", visual_type="diagram"),
    ]
    script = ShortScript(job_id=job_id, title="Hidden Tolls", hook="Zero fee is a myth.", scenes=scenes, realistic_ai_visuals=True)
    (job_dir / "short.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")

    # Synthetic audio manifest & WAV (avoids network dependency in unit tests)
    wav_path = job_dir / "audio" / "narration.wav"
    _make_sine_wav(wav_path, duration_sec=4.5)
    manifest = {
        "job_id": job_id,
        "engine": "synthetic-test",
        "full_audio_path": "audio/narration.wav",
        "total_duration_sec": 4.5,
        "scenes": [
            {"scene_id": 1, "narration": scenes[0].narration, "start_sec": 0.0, "end_sec": 1.5, "duration_sec": 1.5},
            {"scene_id": 2, "narration": scenes[1].narration, "start_sec": 1.5, "end_sec": 3.0, "duration_sec": 1.5},
            {"scene_id": 3, "narration": scenes[2].narration, "start_sec": 3.0, "end_sec": 4.5, "duration_sec": 1.5},
        ],
    }
    (job_dir / "audio_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    srt_path = generate_captions(job_id, jobs_root=tmp_path)
    assert srt_path.exists() and "-->" in srt_path.read_text(encoding="utf-8")

    vis = build_job_visuals(job_id, jobs_root=tmp_path, use_live_apis=False)
    assert len(vis["scenes"]) == 3

    covers = generate_covers(job_id, jobs_root=tmp_path)
    assert covers["cover"].exists() and covers["hero"].exists()

    with track_stage(job_id, "render", jobs_root=tmp_path) as bag:
        out_mp4 = render_short(job_id, jobs_root=tmp_path, burn_captions=False)
        bag["tokens"] = 1200

    assert out_mp4.exists()
    # Strict 55-90s QA must flag a 4.5s clip as too short
    strict_qa = run_qa(job_id, jobs_root=tmp_path)
    assert strict_qa["passed"] is False
    assert any(c["name"] == "duration_bounds" and not c["passed"] for c in strict_qa["checks"])

    # With test duration bounds, resolution/audio/captions/rights all pass
    relaxed_qa = run_qa(job_id, jobs_root=tmp_path, min_duration_sec=2.0, max_duration_sec=10.0)
    assert relaxed_qa["passed"] is True

    preview_path = build_preview_html(job_id, jobs_root=tmp_path)
    assert preview_path.exists() and "Margin Notes" in preview_path.read_text(encoding="utf-8")

    tel = load_telemetry(job_dir)
    assert tel["total_tokens"] == 1200 and len(tel["stages"]) == 1


def test_animate_scenes_ingests_colab_local_ext_dir(tmp_path: Path) -> None:
    from marginnotes.animate import animate_scenes

    job_id = "MN-COLAB"
    jobs.init_job(job_id, topic="Colab Animation Test", angle="GPU offload", jobs_root=tmp_path)
    job_dir = tmp_path / job_id
    script = ShortScript(
        job_id=job_id,
        title="Colab Test",
        hook="Testing Colab offload.",
        scenes=[
            Scene(scene_id=1, narration="Scene 1.", on_screen_text="ONE", visual_type="ai_animated"),
            Scene(scene_id=2, narration="Scene 2.", on_screen_text="TWO", visual_type="ai_image"),
            Scene(scene_id=3, narration="Scene 3.", on_screen_text="THREE", visual_type="diagram"),
        ],
    )
    (job_dir / "short.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    ext_dir = job_dir / "animated_ext"
    ext_dir.mkdir(parents=True, exist_ok=True)
    (ext_dir / "scene_01_anim.mp4").write_bytes(b"fake-colab-mp4")

    res = animate_scenes(job_id, jobs_root=tmp_path, use_drive_sync=False)
    assert res["est_cost_inr"] == 0.0
    assert res["animated_clips"]["1"] == "animated/scene_01_anim.mp4"
    assert (job_dir / "animated" / "scene_01_anim.mp4").exists()

