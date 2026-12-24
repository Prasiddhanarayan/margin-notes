"""Google Drive two-way sync helpers for Google Colab T4 GPU offloading (voice + animation).

Pushes `short.json` and `ai_animated` keyframe PNGs to:
  AI portfolio/Margin Notes/jobs/<JOB_ID>/
and pulls Colab-rendered MP4 animation clips back from:
  AI portfolio/Margin Notes/jobs/<JOB_ID>/animated_ext/
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import get_env, load_config, resolve_repo_path
from marginnotes.models import ShortScript

VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm"}


def _build_drive_service(
    sa_json_path: str | Path | None = None,
    *,
    write: bool = False,
) -> Any | None:
    """Return an authenticated Google Drive v3 client (preferring user OAuth drive_token.json over SA)."""
    from googleapiclient.discovery import build

    # 1. Prefer personal Drive OAuth token (uses user's own Drive quota & sees all user folders)
    token_path = resolve_repo_path(get_env("DRIVE_TOKEN_JSON_PATH", "secrets/drive_token.json"))
    if token_path.exists():
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials

            scopes = ["https://www.googleapis.com/auth/drive"]
            creds = Credentials.from_authorized_user_file(str(token_path), scopes)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                token_path.write_text(creds.to_json(), encoding="utf-8")
            if creds and creds.valid:
                return build("drive", "v3", credentials=creds, cache_discovery=False)
        except Exception:
            pass

    # 2. Fallback to Service Account JSON
    sa_raw = sa_json_path or get_env("GOOGLE_SA_JSON_PATH", "secrets/sa.json")
    sa_path = resolve_repo_path(sa_raw)
    if not sa_path.exists():
        return None
    try:
        from google.oauth2 import service_account

        scopes = (
            ["https://www.googleapis.com/auth/drive"]
            if write
            else ["https://www.googleapis.com/auth/drive.readonly"]
        )
        creds = service_account.Credentials.from_service_account_file(str(sa_path), scopes=scopes)
        return build("drive", "v3", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def _find_drive_child(
    service: Any,
    parent_id: str,
    name: str,
    *,
    is_folder: bool = False,
) -> str | None:
    safe_name = name.replace("'", "\\'")
    mime_filter = (
        "and mimeType = 'application/vnd.google-apps.folder'"
        if is_folder
        else "and mimeType != 'application/vnd.google-apps.folder'"
    )
    q = f"'{parent_id}' in parents and name = '{safe_name}' {mime_filter} and trashed = false"
    resp = service.files().list(q=q, fields="files(id, name)", pageSize=5).execute()
    files = resp.get("files", [])
    return files[0]["id"] if files else None


def _ensure_drive_subfolder(service: Any, parent_id: str, folder_name: str) -> str:
    existing = _find_drive_child(service, parent_id, folder_name, is_folder=True)
    if existing:
        return existing
    meta = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    created = service.files().create(body=meta, fields="id").execute()
    return str(created["id"])


def _upsert_drive_file(service: Any, parent_id: str, local_path: Path, mime_type: str) -> str:
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=False)
    existing_id = _find_drive_child(service, parent_id, local_path.name, is_folder=False)
    if existing_id:
        updated = service.files().update(fileId=existing_id, media_body=media, fields="id").execute()
        return str(updated["id"])
    meta = {"name": local_path.name, "parents": [parent_id]}
    created = service.files().create(body=meta, media_body=media, fields="id").execute()
    return str(created["id"])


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


def _resolve_drive_jobs_folder_id(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    cfg = load_config()
    anim_id = str(cfg.get("animation", {}).get("drive_jobs_folder_id", "")).strip()
    if anim_id:
        return anim_id
    return str(cfg.get("tts", {}).get("drive_jobs_folder_id", "")).strip()


def push_job_for_colab(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    drive_jobs_folder_id: str | None = None,
    sa_json_path: str | Path | None = None,
) -> dict[str, Any]:
    """Upload `short.json` and `ai_animated` keyframes to Google Drive for Colab T4 processing."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    short_path = job_dir / "short.json"
    if not short_path.exists():
        raise FileNotFoundError(f"Missing {short_path}. Run draft_short first.")

    script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
    ai_scene_ids = [s.scene_id for s in script.scenes if s.visual_type == "ai_animated"]

    root_folder_id = _resolve_drive_jobs_folder_id(drive_jobs_folder_id)
    if not root_folder_id:
        raise ValueError("Missing drive_jobs_folder_id in config.yaml under tts/animation.")

    service = _build_drive_service(sa_json_path=sa_json_path, write=True)
    if service is None:
        raise FileNotFoundError("Google Drive service account (secrets/sa.json) is missing or unreadable.")

    job_folder_id = _ensure_drive_subfolder(service, root_folder_id, job_id)
    uploaded: list[str] = []

    _upsert_drive_file(service, job_folder_id, short_path, "application/json")
    uploaded.append("short.json")

    if ai_scene_ids:
        kf_folder_id = _ensure_drive_subfolder(service, job_folder_id, "keyframes")
        for sid in ai_scene_ids:
            kf_path = job_dir / "visuals" / f"scene_{sid:02d}.png"
            if kf_path.exists():
                _upsert_drive_file(service, kf_folder_id, kf_path, "image/png")
                uploaded.append(f"keyframes/scene_{sid:02d}.png")

    return {
        "job_id": job_id,
        "drive_job_folder_id": job_folder_id,
        "ai_animated_scenes": ai_scene_ids,
        "uploaded_files": uploaded,
        "colab_notebook": "notebooks/colab_gpu_worker.ipynb",
    }


def pull_colab_animations_from_drive(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    drive_jobs_folder_id: str | None = None,
    sa_json_path: str | Path | None = None,
) -> Path | None:
    """Download Colab-generated MP4 clips from Google Drive into jobs/<job_id>/animated_ext/."""
    root_folder_id = _resolve_drive_jobs_folder_id(drive_jobs_folder_id)
    if not root_folder_id:
        return None

    service = _build_drive_service(sa_json_path=sa_json_path, write=False)
    if service is None:
        return None

    try:
        job_folder_id = _find_drive_child(service, root_folder_id, job_id, is_folder=True)
        if not job_folder_id:
            return None

        anim_folder_id = _find_drive_child(service, job_folder_id, "animated_ext", is_folder=True)
        if not anim_folder_id:
            return None

        q = f"'{anim_folder_id}' in parents and trashed = false"
        resp = service.files().list(q=q, fields="files(id, name, mimeType)", pageSize=50).execute()
        video_files = [
            f
            for f in resp.get("files", [])
            if Path(str(f.get("name", ""))).suffix.lower() in VIDEO_EXTENSIONS
        ]
        if not video_files:
            return None

        job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
        local_ext_dir = job_dir / "animated_ext"
        local_ext_dir.mkdir(parents=True, exist_ok=True)

        for f in video_files:
            fname = str(f["name"])
            _download_drive_file(service, f["id"], local_ext_dir / fname)

        return local_ext_dir
    except Exception:
        return None
