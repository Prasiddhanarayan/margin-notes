"""Voiceover pipeline: Colab Chatterbox WAV ingestion + edge-tts dev fallback (Step 1.34)."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import load_config
from marginnotes.models import ShortScript
from marginnotes.rights import log_asset_right


def probe_duration_sec(media_path: Path) -> float:
    """Return exact duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return round(float(proc.stdout.strip()), 3)


def _synthesize_edge_tts_scene(text: str, out_mp3: Path, voice: str) -> None:
    import edge_tts

    async def _run() -> None:
        comm = edge_tts.Communicate(text=text, voice=voice)
        await comm.save(str(out_mp3))

    asyncio.run(_run())


def _convert_to_wav(src_path: Path, dst_wav: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src_path),
            "-ar",
            "44100",
            "-ac",
            "1",
            str(dst_wav),
        ],
        capture_output=True,
        check=True,
    )


def concat_audio_files(wav_paths: list[Path], out_wav: Path) -> None:
    """Concatenate per-scene WAV files into one narration.wav via FFmpeg concat demuxer."""
    list_file = out_wav.parent / "audio_concat.txt"
    lines = [f"file '{p.resolve().as_posix()}'" for p in wav_paths]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        capture_output=True,
        check=True,
    )


def generate_audio(
    job_id: str,
    *,
    use_external_audio: Path | None = None,
    jobs_root: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Generate per-scene WAV narration and audio_manifest.json.

    If `use_external_audio` points to a folder of Colab Chatterbox `scene_XX.wav` files
    (or a single WAV file), ingests and probes them directly. Otherwise synthesizes via
    local `edge-tts` using the English voice configured in config.yaml.
    """
    cfg = load_config()
    voice_name = cfg.get("tts", {}).get("edge_voice", "en-IN-PrabhatNeural")

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    short_path = job_dir / "short.json"
    if not short_path.exists():
        raise FileNotFoundError(f"Missing {short_path}. Run draft_short first.")

    script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "short_hash": jobs.compute_input_hash(script.model_dump()),
        "external_audio": str(use_external_audio) if use_external_audio else "",
        "voice": voice_name,
    }
    manifest_path = job_dir / "audio_manifest.json"
    if not force and manifest_path.exists() and not jobs.should_run_stage(job_id, "audio", payload, jobs_root=jobs_root):
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    try:
        scene_entries: list[dict[str, Any]] = []
        wav_files: list[Path] = []
        cursor_sec = 0.0
        engine_used = "colab_chatterbox" if use_external_audio else f"edge-tts ({voice_name})"

        if use_external_audio and use_external_audio.is_file():
            # Single combined external WAV — distribute timings proportionally by scene word count
            full_wav = audio_dir / "narration.wav"
            _convert_to_wav(use_external_audio, full_wav)
            total_dur = probe_duration_sec(full_wav)
            total_words = sum(max(1, len(s.narration.split())) for s in script.scenes)
            for scene in script.scenes:
                share = max(1, len(scene.narration.split())) / total_words
                dur = round(total_dur * share, 3)
                scene_entries.append(
                    {
                        "scene_id": scene.scene_id,
                        "narration": scene.narration,
                        "audio_path": str(full_wav.relative_to(job_dir)),
                        "start_sec": round(cursor_sec, 3),
                        "end_sec": round(cursor_sec + dur, 3),
                        "duration_sec": dur,
                    }
                )
                cursor_sec += dur
        else:
            for scene in script.scenes:
                scene_wav = audio_dir / f"scene_{scene.scene_id:02d}.wav"
                if use_external_audio and use_external_audio.is_dir():
                    ext_candidate = use_external_audio / f"scene_{scene.scene_id:02d}.wav"
                    if not ext_candidate.exists():
                        raise FileNotFoundError(f"Expected Colab WAV {ext_candidate} not found.")
                    shutil.copy2(ext_candidate, scene_wav)
                else:
                    tmp_mp3 = audio_dir / f"scene_{scene.scene_id:02d}.mp3"
                    _synthesize_edge_tts_scene(scene.narration, tmp_mp3, voice=voice_name)
                    _convert_to_wav(tmp_mp3, scene_wav)
                    tmp_mp3.unlink(missing_ok=True)

                dur = probe_duration_sec(scene_wav)
                wav_files.append(scene_wav)
                scene_entries.append(
                    {
                        "scene_id": scene.scene_id,
                        "narration": scene.narration,
                        "audio_path": str(scene_wav.relative_to(job_dir)),
                        "start_sec": round(cursor_sec, 3),
                        "end_sec": round(cursor_sec + dur, 3),
                        "duration_sec": dur,
                    }
                )
                cursor_sec += dur

            full_wav = audio_dir / "narration.wav"
            concat_audio_files(wav_files, full_wav)

        manifest = {
            "job_id": job_id,
            "engine": engine_used,
            "full_audio_path": "audio/narration.wav",
            "total_duration_sec": round(cursor_sec, 3),
            "scenes": scene_entries,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        log_asset_right(
            job_dir,
            asset_path="audio/narration.wav",
            asset_type="voiceover",
            source=engine_used,
            license_name="Author voice clone" if use_external_audio else "Microsoft Edge TTS (dev)",
            realistic_ai=bool(use_external_audio),
        )

        jobs.mark_stage_done(
            job_id,
            "audio",
            payload,
            artifacts=["audio/narration.wav", "audio_manifest.json"],
            metadata={"total_duration_sec": manifest["total_duration_sec"], "engine": engine_used},
            jobs_root=jobs_root,
        )
        return manifest
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "audio", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
