"""Synced English SRT caption generator from audio_manifest.json (Step 1.38)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from marginnotes import jobs


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS,mmm for SubRip (.srt)."""
    total_ms = max(0, int(round(seconds * 1000)))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    mins = total_min % 60
    hrs = total_min // 60
    return f"{hrs:02d}:{mins:02d}:{sec:02d},{ms:03d}"


def chunk_words(text: str, max_words: int = 5) -> list[str]:
    """Split narration text into crisp 3-5 word chunks for vertical Short captions."""
    words = text.strip().split()
    if not words:
        return []
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def build_srt_from_manifest(manifest: dict[str, Any], max_words_per_cue: int = 5) -> str:
    """Convert audio_manifest.json scenes into a timed English SRT string."""
    blocks: list[str] = []
    cue_index = 1

    for scene in manifest.get("scenes", []):
        narration = str(scene.get("narration", "")).strip()
        start = float(scene.get("start_sec", 0.0))
        end = float(scene.get("end_sec", start))
        dur = max(0.2, end - start)
        chunks = chunk_words(narration, max_words=max_words_per_cue)
        if not chunks:
            continue

        total_chars = sum(max(1, len(c)) for c in chunks)
        cursor = start
        for idx, chunk in enumerate(chunks):
            share = max(1, len(chunk)) / total_chars
            chunk_end = end if idx == len(chunks) - 1 else min(end, cursor + dur * share)
            blocks.append(
                f"{cue_index}\n"
                f"{format_srt_timestamp(cursor)} --> {format_srt_timestamp(chunk_end)}\n"
                f"{chunk}\n"
            )
            cursor = chunk_end
            cue_index += 1

    return "\n".join(blocks).strip() + ("\n" if blocks else "")


def generate_captions(
    job_id: str,
    *,
    max_words_per_cue: int = 5,
    jobs_root: Path | None = None,
    force: bool = False,
) -> Path:
    """Generate jobs/<id>/captions.srt synced to audio_manifest.json."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    manifest_path = job_dir / "audio_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing {manifest_path}. Run audio stage first.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload = {"manifest_hash": jobs.compute_input_hash(manifest), "max_words": max_words_per_cue}
    srt_path = job_dir / "captions.srt"

    if not force and srt_path.exists() and not jobs.should_run_stage(job_id, "captions", payload, jobs_root=jobs_root):
        return srt_path

    try:
        srt_text = build_srt_from_manifest(manifest, max_words_per_cue=max_words_per_cue)
        srt_path.write_text(srt_text, encoding="utf-8")
        jobs.mark_stage_done(
            job_id,
            "captions",
            payload,
            artifacts=["captions.srt"],
            metadata={"cues": srt_text.count("-->")},
            jobs_root=jobs_root,
        )
        return srt_path
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "captions", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
