"""YouTube Data API v3 OAuth2 Desktop flow & private-by-default Short uploader (Steps 1.57-1.58)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import get_env, resolve_repo_path
from marginnotes.models import ShortScript
from marginnotes.rights import load_rights_log

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def get_youtube_credentials(
    client_json_path: str | Path | None = None,
    token_json_path: str | Path | None = None,
) -> Any:
    """Load cached OAuth2 token or run local Desktop App browser consent flow."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    cpath = resolve_repo_path(client_json_path or get_env("YT_CLIENT_JSON_PATH", "secrets/yt_client.json"))
    tpath = resolve_repo_path(token_json_path or get_env("YT_TOKEN_JSON_PATH", "secrets/yt_token.json"))

    if not cpath.exists():
        raise FileNotFoundError(
            f"YouTube OAuth client JSON missing at {cpath}. "
            "Download a Desktop App OAuth client from Google Cloud Console and save it to secrets/yt_client.json."
        )

    creds = None
    if tpath.exists():
        creds = Credentials.from_authorized_user_file(str(tpath), YOUTUBE_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(cpath), YOUTUBE_SCOPES)
            creds = flow.run_local_server(port=0)
        tpath.parent.mkdir(parents=True, exist_ok=True)
        tpath.write_text(creds.to_json(), encoding="utf-8")

    return creds


def build_youtube_payload(
    job_id: str,
    *,
    newsletter_url: str = "",
    privacy_status: str = "private",
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Construct the exact YouTube Data API videos.insert request body with AI disclosure."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    script = ShortScript.model_validate_json((job_dir / "short.json").read_text(encoding="utf-8"))
    rights = load_rights_log(job_dir)
    synthetic = bool(rights.get("contains_synthetic_media") or script.realistic_ai_visuals)

    desc_lines = [script.hook.strip(), ""]
    if newsletter_url:
        desc_lines.append(f"Read the full researched newsletter issue: {newsletter_url}")
    desc_lines.append("")
    if synthetic:
        desc_lines.append(
            "AI Disclosure: Parts of the visuals, animation, or voiceover in this Short were generated using AI tools."
        )
    desc_lines.append("#Shorts #MarginNotes")

    title = script.title.strip()
    if "#Shorts" not in title and len(title) <= 90:
        title = f"{title} #Shorts"

    return {
        "snippet": {
            "title": title[:100],
            "description": "\n".join(desc_lines).strip(),
            "tags": ["Margin Notes", "India", "Indian Society", "Philosophy", "Psychology", "Sociology", "Economics", "Shorts"],
            "categoryId": "27",  # Education
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": synthetic,
        },
    }


def upload_short_to_youtube(
    job_id: str,
    *,
    newsletter_url: str = "",
    privacy_status: str = "private",
    dry_run: bool = False,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Upload jobs/<id>/short.mp4 to YouTube Shorts (private by default)."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    video_path = job_dir / "short.mp4"
    if not video_path.exists():
        raise FileNotFoundError(f"Missing {video_path}. Run render stage first.")

    body = build_youtube_payload(
        job_id,
        newsletter_url=newsletter_url,
        privacy_status=privacy_status,
        jobs_root=jobs_root,
    )

    if dry_run:
        return {
            "dry_run": True,
            "video_path": str(video_path),
            "payload": body,
            "youtube_url": f"https://youtube.com/shorts/DRY_RUN_{job_id}",
        }

    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = get_youtube_credentials()
    youtube = build("youtube", "v3", credentials=creds)
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    yt_url = f"https://youtube.com/shorts/{video_id}"
    return {
        "dry_run": False,
        "video_id": video_id,
        "youtube_url": yt_url,
        "privacy_status": privacy_status,
        "contains_synthetic_media": body["status"]["containsSyntheticMedia"],
    }
