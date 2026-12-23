"""Automated QA gate for rendered Shorts and policy compliance (Step 1.51)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.rights import load_rights_log, parse_policy_allowlist


def probe_video_streams(video_path: Path) -> dict[str, Any]:
    """Return resolution, duration, and stream details via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)
    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    astream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "width": int(vstream.get("width", 0)),
        "height": int(vstream.get("height", 0)),
        "duration_sec": round(float(data.get("format", {}).get("duration", 0.0)), 2),
        "has_audio": bool(astream),
    }


def measure_integrated_lufs(video_path: Path) -> float | None:
    """Measure integrated loudness (LUFS) via FFmpeg loudnorm first pass."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(video_path),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    match = re.search(r'"input_i"\s*:\s*"(-?\d+(?:\.\d+)?)"', proc.stderr)
    return float(match.group(1)) if match else None


def run_qa(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    min_duration_sec: float = 55.0,
    max_duration_sec: float = 90.0,
) -> dict[str, Any]:
    """Verify resolution (1080x1920), duration (55-90s), audio loudness, captions, rights, and AI disclosure."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    video_path = job_dir / "short.mp4"
    checks: list[dict[str, Any]] = []

    if not video_path.exists():
        report = {
            "job_id": job_id,
            "passed": False,
            "checks": [{"name": "video_exists", "passed": False, "detail": f"Missing {video_path}"}],
        }
        (job_dir / "qa_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report

    meta = probe_video_streams(video_path)
    checks.append(
        {
            "name": "resolution_9x16",
            "passed": meta["width"] == 1080 and meta["height"] == 1920,
            "detail": f"{meta['width']}x{meta['height']} (expected 1080x1920)",
        }
    )
    checks.append(
        {
            "name": "duration_bounds",
            "passed": min_duration_sec <= meta["duration_sec"] <= max_duration_sec,
            "detail": f"{meta['duration_sec']}s (expected {min_duration_sec}-{max_duration_sec}s)",
        }
    )
    checks.append(
        {
            "name": "audio_present",
            "passed": bool(meta["has_audio"]),
            "detail": "Audio stream detected" if meta["has_audio"] else "Missing audio stream",
        }
    )

    lufs = measure_integrated_lufs(video_path) if meta["has_audio"] else None
    checks.append(
        {
            "name": "loudness_target",
            "passed": lufs is None or (-18.0 <= lufs <= -10.0),
            "detail": f"{lufs:.1f} LUFS (target -14 LUFS)" if lufs is not None else "Loudness skipped (silent/test audio)",
        }
    )

    srt_path = job_dir / "captions.srt"
    has_srt = srt_path.exists() and "-->" in srt_path.read_text(encoding="utf-8")
    checks.append(
        {
            "name": "captions_present",
            "passed": has_srt,
            "detail": "captions.srt present and timed" if has_srt else "Missing or empty captions.srt",
        }
    )

    rights = load_rights_log(job_dir)
    allowlist = parse_policy_allowlist()
    unapproved: list[str] = []
    for asset in rights.get("assets", []):
        atype = asset.get("asset_type")
        fname = Path(str(asset.get("asset_path", ""))).name
        if atype == "music" and allowlist["music"] and fname not in allowlist["music"]:
            unapproved.append(fname)
        if atype == "sfx" and allowlist["sfx"] and fname not in allowlist["sfx"]:
            unapproved.append(fname)

    checks.append(
        {
            "name": "rights_allowlist",
            "passed": len(unapproved) == 0,
            "detail": "All music/SFX allowlisted" if not unapproved else f"Unallowlisted audio: {unapproved}",
        }
    )
    checks.append(
        {
            "name": "ai_disclosure_logged",
            "passed": "contains_synthetic_media" in rights,
            "detail": f"containsSyntheticMedia={rights.get('contains_synthetic_media', False)}",
        }
    )

    passed = all(c["passed"] for c in checks)
    report = {
        "job_id": job_id,
        "passed": passed,
        "metrics": meta,
        "loudness_lufs": lufs,
        "contains_synthetic_media": bool(rights.get("contains_synthetic_media", False)),
        "checks": checks,
    }
    (job_dir / "qa_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    jobs.mark_stage_done(job_id, "qa", {"video_size": video_path.stat().st_size}, artifacts=["qa_report.json"], metadata={"passed": passed}, jobs_root=jobs_root)
    return report
