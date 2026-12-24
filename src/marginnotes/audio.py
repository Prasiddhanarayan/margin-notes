"""Voiceover pipeline: Google Drive / Colab Chatterbox WAV ingestion + edge-tts fallback (Step 1.34)."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import REPO_ROOT, get_env, load_config, resolve_repo_path
from marginnotes.models import ShortScript
from marginnotes.rights import log_asset_right

AUDIO_EXTENSIONS = {".wav", ".m4a", ".mp3", ".aac", ".ogg", ".flac"}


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

    last_exc: Exception | None = None
    for _ in range(2):
        try:
            asyncio.run(_run())
            return
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    if last_exc is not None:
        raise last_exc


def _synthesize_macos_say_scene(text: str, out_wav: Path) -> None:
    """Offline macOS `say` fallback (Rishi en-IN if available) when edge-tts is unreachable."""
    tmp_aiff = out_wav.with_suffix(".aiff")
    # Try Rishi (Indian English) first, fall back to system default voice
    for cmd in (
        ["say", "-v", "Rishi", "-r", "168", "-o", str(tmp_aiff), text],
        ["say", "-r", "168", "-o", str(tmp_aiff), text],
    ):
        proc = subprocess.run(cmd, capture_output=True)
        if proc.returncode == 0 and tmp_aiff.exists():
            _convert_to_wav(tmp_aiff, out_wav)
            tmp_aiff.unlink(missing_ok=True)
            return
    raise RuntimeError("macOS `say` fallback failed to synthesize scene audio.")


def _convert_to_wav(src_path: Path, dst_wav: Path, sample_rate: int = 44100) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src_path),
            "-ar",
            str(sample_rate),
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


# ---------------------------------------------------------------------------
# Google Drive audio sync helpers (Service Account read-only)
# ---------------------------------------------------------------------------
def _build_drive_service(sa_json_path: str | Path | None = None) -> Any | None:
    """Return an authenticated Google Drive v3 client (preferring user OAuth drive_token.json over SA)."""
    from googleapiclient.discovery import build

    token_path = resolve_repo_path(get_env("DRIVE_TOKEN_JSON_PATH", "secrets/drive_token.json"))
    if token_path.exists():
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials

            creds = Credentials.from_authorized_user_file(
                str(token_path),
                ["https://www.googleapis.com/auth/drive"],
            )
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                token_path.write_text(creds.to_json(), encoding="utf-8")
            if creds and creds.valid:
                return build("drive", "v3", credentials=creds, cache_discovery=False)
        except Exception:
            pass

    sa_raw = sa_json_path or get_env("GOOGLE_SA_JSON_PATH", "secrets/sa.json")
    sa_path = resolve_repo_path(sa_raw)
    if not sa_path.exists():
        return None
    try:
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            str(sa_path),
            scopes=["https://www.googleapis.com/auth/drive.readonly"],
        )
        return build("drive", "v3", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def _download_drive_file(service: Any, file_id: str, dest_path: Path) -> Path:
    from googleapiclient.http import MediaIoBaseDownload

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    request = service.files().get_media(fileId=file_id)
    with io.FileIO(str(dest_path), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest_path


def _find_drive_subfolder(service: Any, parent_id: str, folder_name: str) -> str | None:
    safe_name = folder_name.replace("'", "\\'")
    q = (
        f"'{parent_id}' in parents and name = '{safe_name}' "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    resp = service.files().list(q=q, fields="files(id, name)", pageSize=5).execute()
    files = resp.get("files", [])
    return files[0]["id"] if files else None


def sync_voice_sample_from_drive(
    dest_wav: Path | None = None,
    *,
    folder_id: str | None = None,
    sa_json_path: str | Path | None = None,
) -> Path | None:
    """Download the latest voice reference sample from Google Drive into voice/ref.wav.

    Supports .wav, .m4a, .mp3, .aac, .ogg, and .flac; auto-converts to 24 kHz mono WAV.
    Returns the local Path if downloaded, or None if unavailable/empty.
    """
    cfg = load_config()
    tts_cfg = cfg.get("tts", {})
    target_folder_id = (folder_id or tts_cfg.get("drive_voice_folder_id", "")).strip()
    if not target_folder_id:
        return None

    service = _build_drive_service(sa_json_path=sa_json_path)
    if service is None:
        return None

    try:
        q = f"'{target_folder_id}' in parents and trashed = false"
        resp = (
            service.files()
            .list(
                q=q,
                orderBy="modifiedTime desc",
                fields="files(id, name, mimeType, modifiedTime)",
                pageSize=20,
            )
            .execute()
        )
        files = resp.get("files", [])
    except Exception:
        return None

    preferred_name = str(tts_cfg.get("drive_ref_filename", "ref.wav")).strip().lower()
    chosen: dict[str, Any] | None = None
    for f in files:
        name = str(f.get("name", ""))
        if name.lower() == preferred_name:
            chosen = f
            break
    if chosen is None:
        for f in files:
            name = str(f.get("name", ""))
            if Path(name).suffix.lower() in AUDIO_EXTENSIONS:
                chosen = f
                break
    if chosen is None:
        return None

    out_wav = dest_wav or (REPO_ROOT / "voice" / "ref.wav")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_name = str(chosen["name"])
    raw_path = out_wav.parent / f"_drive_download_{raw_name}"
    _download_drive_file(service, chosen["id"], raw_path)
    _convert_to_wav(raw_path, out_wav, sample_rate=24000)
    raw_path.unlink(missing_ok=True)
    return out_wav


def sync_job_audio_from_drive(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    drive_jobs_folder_id: str | None = None,
    sa_json_path: str | Path | None = None,
) -> Path | None:
    """Download Colab-generated audio for `job_id` from Google Drive into jobs/<id>/audio_ext/.

    Looks for `AI portfolio/Margin Notes/jobs/<job_id>/audio_ext/` (or audio files directly
    inside `jobs/<job_id>/`). Returns the local directory (or single file) if audio was found.
    """
    cfg = load_config()
    tts_cfg = cfg.get("tts", {})
    root_folder_id = (drive_jobs_folder_id or tts_cfg.get("drive_jobs_folder_id", "")).strip()
    if not root_folder_id:
        return None

    service = _build_drive_service(sa_json_path=sa_json_path)
    if service is None:
        return None

    try:
        job_folder_id = _find_drive_subfolder(service, root_folder_id, job_id)
        if not job_folder_id:
            return None

        audio_folder_id = _find_drive_subfolder(service, job_folder_id, "audio_ext") or job_folder_id
        q = f"'{audio_folder_id}' in parents and trashed = false"
        resp = (
            service.files()
            .list(q=q, fields="files(id, name, mimeType)", pageSize=50)
            .execute()
        )
        audio_files = [
            f for f in resp.get("files", [])
            if Path(str(f.get("name", ""))).suffix.lower() in AUDIO_EXTENSIONS
        ]
        if not audio_files:
            return None

        job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
        local_ext_dir = job_dir / "audio_ext"
        local_ext_dir.mkdir(parents=True, exist_ok=True)

        downloaded: list[Path] = []
        for f in audio_files:
            fname = str(f["name"])
            dst = local_ext_dir / fname
            _download_drive_file(service, f["id"], dst)
            downloaded.append(dst)

        scene_wavs = [p for p in downloaded if p.name.startswith("scene_") and p.suffix.lower() == ".wav"]
        if scene_wavs:
            return local_ext_dir
        if len(downloaded) == 1:
            return downloaded[0]
        return local_ext_dir
    except Exception:
        return None


def _resolve_external_audio(
    job_id: str,
    use_external_audio: Path | None,
    *,
    jobs_root: Path | None = None,
    use_colab_cloned_voice: bool = True,
) -> Path | None:
    """Resolve external cloned-voice audio from explicit path, local audio_ext/, or Google Drive."""
    if use_external_audio is not None:
        return use_external_audio
    if not use_colab_cloned_voice:
        return None

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    local_ext = job_dir / "audio_ext"
    if local_ext.is_dir() and any(local_ext.glob("scene_*.wav")):
        return local_ext

    return sync_job_audio_from_drive(job_id, jobs_root=jobs_root)


def generate_audio(
    job_id: str,
    *,
    use_external_audio: Path | None = None,
    jobs_root: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Generate per-scene WAV narration and audio_manifest.json.

    Resolution order when `tts.use_colab_cloned_voice` is true:
    1. Explicit `use_external_audio` path (folder of `scene_XX.wav` or single WAV/audio file)
    2. Local `jobs/<job_id>/audio_ext/` folder
    3. Google Drive `AI portfolio/Margin Notes/jobs/<job_id>/audio_ext/`
    4. Fallback to local `edge-tts` using `tts.edge_voice` from config.yaml
    """
    cfg = load_config()
    tts_cfg = cfg.get("tts", {})
    voice_name = tts_cfg.get("edge_voice", "en-IN-PrabhatNeural")
    use_colab = bool(tts_cfg.get("use_colab_cloned_voice", True))

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    short_path = job_dir / "short.json"
    if not short_path.exists():
        raise FileNotFoundError(f"Missing {short_path}. Run draft_short first.")

    script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    resolved_external = _resolve_external_audio(
        job_id,
        use_external_audio,
        jobs_root=jobs_root,
        use_colab_cloned_voice=use_colab,
    )

    payload = {
        "short_hash": jobs.compute_input_hash(script.model_dump()),
        "external_audio": str(resolved_external) if resolved_external else "",
        "voice": voice_name,
    }
    manifest_path = job_dir / "audio_manifest.json"
    if not force and manifest_path.exists() and not jobs.should_run_stage(job_id, "audio", payload, jobs_root=jobs_root):
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    try:
        scene_entries: list[dict[str, Any]] = []
        wav_files: list[Path] = []
        cursor_sec = 0.0
        engine_used = "colab_chatterbox" if resolved_external else f"edge-tts ({voice_name})"

        if resolved_external and resolved_external.is_file():
            # Single combined external audio file — distribute timings proportionally by scene word count
            full_wav = audio_dir / "narration.wav"
            _convert_to_wav(resolved_external, full_wav)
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
                if resolved_external and resolved_external.is_dir():
                    ext_candidate = resolved_external / f"scene_{scene.scene_id:02d}.wav"
                    if not ext_candidate.exists():
                        raise FileNotFoundError(f"Expected Colab WAV {ext_candidate} not found.")
                    shutil.copy2(ext_candidate, scene_wav)
                else:
                    tmp_mp3 = audio_dir / f"scene_{scene.scene_id:02d}.mp3"
                    try:
                        _synthesize_edge_tts_scene(scene.narration, tmp_mp3, voice=voice_name)
                        _convert_to_wav(tmp_mp3, scene_wav)
                        tmp_mp3.unlink(missing_ok=True)
                    except Exception:
                        tmp_mp3.unlink(missing_ok=True)
                        _synthesize_macos_say_scene(scene.narration, scene_wav)
                        engine_used = "macos-say-fallback"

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
            license_name="Author voice clone" if resolved_external else "Microsoft Edge TTS (dev)",
            realistic_ai=bool(resolved_external),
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
