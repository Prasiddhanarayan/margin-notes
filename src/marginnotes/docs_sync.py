"""Two-way Google Docs sync for live editing of Newsletter (article.md) & Short Script (short.json).

Workflow:
1. After drafting or revising, `push_newsletter_doc` / `push_short_doc` create versioned native
   Google Docs inside `AI portfolio/Margin Notes/jobs/<JOB_ID>/` so the author can edit them
   directly in Google Docs.
2. After the author makes live edits in Google Docs, `pull_newsletter_doc` / `pull_short_doc`
   (or `sync_job_docs_from_drive`) export the Docs back to Markdown, archive the prior local
   version, validate the Short script against Pydantic `ShortScript`, and update local
   `article.md` / `short.json` + `job.json` hashes so downstream stages pick up the finalized text.

Auth:
- Uses personal Google Drive OAuth token (`secrets/drive_token.json`, created once via
  `marginnotes auth-drive` using `secrets/yt_client.json`) so native Google Docs can be created
  under the user's own Drive quota.
- Falls back to Service Account (`secrets/sa.json`) for read/export if `drive_token.json` is absent.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.colab_sync import _ensure_drive_subfolder, _find_drive_child, _resolve_drive_jobs_folder_id
from marginnotes.config import get_env, resolve_repo_path
from marginnotes.models import ChartSpec, Scene, ShortScript

DRIVE_OAUTH_SCOPES = ["https://www.googleapis.com/auth/drive"]
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _drive_token_path() -> Path:
    return resolve_repo_path(get_env("DRIVE_TOKEN_JSON_PATH", "secrets/drive_token.json"))


def _oauth_client_path() -> Path:
    return resolve_repo_path(get_env("DRIVE_CLIENT_JSON_PATH", get_env("YT_CLIENT_JSON_PATH", "secrets/yt_client.json")))


def authorize_drive_oauth(
    client_secret_path: str | Path | None = None,
    token_path: str | Path | None = None,
) -> Path:
    """Run one-time browser OAuth flow and save refreshable Drive credentials to secrets/drive_token.json."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cpath = resolve_repo_path(str(client_secret_path)) if client_secret_path else _oauth_client_path()
    tpath = resolve_repo_path(str(token_path)) if token_path else _drive_token_path()
    if not cpath.exists():
        raise FileNotFoundError(
            f"OAuth client secret not found at {cpath}. "
            "Place your Google Cloud Desktop OAuth JSON at secrets/yt_client.json (or set DRIVE_CLIENT_JSON_PATH)."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(cpath), DRIVE_OAUTH_SCOPES)
    creds = flow.run_local_server(port=0)
    tpath.parent.mkdir(parents=True, exist_ok=True)
    tpath.write_text(creds.to_json(), encoding="utf-8")
    return tpath


def _build_drive_service(
    *,
    write: bool = False,
    token_path: str | Path | None = None,
    sa_json_path: str | Path | None = None,
) -> Any | None:
    """Return an authenticated Google Drive v3 client, preferring user OAuth over Service Account."""
    from googleapiclient.discovery import build

    tpath = resolve_repo_path(str(token_path)) if token_path else _drive_token_path()
    if tpath.exists():
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials

            creds = Credentials.from_authorized_user_file(str(tpath), DRIVE_OAUTH_SCOPES)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                tpath.write_text(creds.to_json(), encoding="utf-8")
            if creds and creds.valid:
                return build("drive", "v3", credentials=creds, cache_discovery=False)
        except Exception:
            pass

    sa_raw = sa_json_path or get_env("GOOGLE_SA_JSON_PATH", "secrets/sa.json")
    sa_path = resolve_repo_path(sa_raw)
    if sa_path.exists():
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
    return None


# ---------------------------------------------------------------------------
# Markdown <-> HTML (for clean Google Docs import) & Export Cleanup
# ---------------------------------------------------------------------------


def _inline_md_to_html(text: str) -> str:
    escaped = html.escape(text, quote=False)
    # Links [label](url)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2">\1</a>',
        escaped,
    )
    # Bold **text**
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    # Italic *text*
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    # Inline code `text`
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return escaped


def markdown_to_simple_html(md_text: str) -> str:
    """Convert Margin Notes Markdown into clean HTML that imports cleanly into Google Docs."""
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = ["<html><body>"]
    in_ul = False
    in_code = False
    code_buf: list[str] = []

    def close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            close_ul()
            if not in_code:
                in_code = True
                code_buf = []
            else:
                out.append("<pre>" + html.escape("\n".join(code_buf)) + "</pre>")
                in_code = False
                code_buf = []
            continue
        if in_code:
            code_buf.append(line)
            continue

        if not stripped:
            close_ul()
            continue

        # Preserve HTML visual markers visibly so the author sees where visuals sit in Google Docs
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            close_ul()
            out.append(f"<p>{html.escape(stripped)}</p>")
            continue

        if stripped.startswith("### "):
            close_ul()
            out.append(f"<h3>{_inline_md_to_html(stripped[4:].strip())}</h3>")
        elif stripped.startswith("## "):
            close_ul()
            out.append(f"<h2>{_inline_md_to_html(stripped[3:].strip())}</h2>")
        elif stripped.startswith("# "):
            close_ul()
            out.append(f"<h1>{_inline_md_to_html(stripped[2:].strip())}</h1>")
        elif stripped.startswith("- ") or stripped.startswith("* "):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline_md_to_html(stripped[2:].strip())}</li>")
        else:
            close_ul()
            out.append(f"<p>{_inline_md_to_html(stripped)}</p>")

    close_ul()
    if in_code and code_buf:
        out.append("<pre>" + html.escape("\n".join(code_buf)) + "</pre>")
    out.append("</body></html>")
    return "\n".join(out)


def clean_exported_markdown(text: str) -> str:
    """Normalize Google Docs Markdown export quirks back into clean local Markdown."""
    cleaned = text.lstrip("\ufeff").replace("\r\n", "\n")
    # Google Docs Markdown export escapes visual markers like \<!-- VISUAL:slot_1 --\>
    cleaned = re.sub(
        r"\\?<\\?!--\s*(VISUAL:[^\s\\>]+)\s*--\\?>",
        r"<!-- \1 -->",
        cleaned,
    )
    # Unescape common Google Docs Markdown escapes like \_ or \* inside comments/URLs
    cleaned = cleaned.replace("\\[", "[").replace("\\]", "]")
    # Collapse 3+ consecutive blank lines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + "\n"


# ---------------------------------------------------------------------------
# ShortScript <-> Human-Editable Markdown (lossless round-trip)
# ---------------------------------------------------------------------------


def short_script_to_markdown(script: ShortScript) -> str:
    """Format a ShortScript into a clean, editable Google Doc Markdown layout."""
    lines: list[str] = [
        f"# Short Script: {script.title}",
        "",
        f"- **Job ID:** {script.job_id}",
        f"- **Version:** v{script.version}",
        f"- **Hook:** {script.hook}",
        f"- **CTA:** {script.cta}",
        f"- **Realistic AI Visuals:** {'true' if script.realistic_ai_visuals else 'false'}",
        f"- **Estimated Total Duration:** {script.estimated_total_sec:.1f}s ({len(script.scenes)} scenes)",
        "",
    ]
    for scene in script.scenes:
        lines.extend(
            [
                f"## Scene {scene.scene_id}",
                f"- **Visual Type:** {scene.visual_type}",
                f"- **On-Screen Text:** {scene.on_screen_text}",
                f"- **SFX:** {scene.sfx}",
                f"- **Estimated Sec:** {scene.computed_duration_sec:.1f}",
                f"- **Visual Prompt:** {scene.visual_prompt}",
                f"- **Narration:** {scene.narration}",
            ]
        )
        if scene.chart_spec is not None:
            lines.append("- **Chart Spec JSON:**")
            lines.append("```json")
            lines.append(scene.chart_spec.model_dump_json(indent=2))
            lines.append("```")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _extract_kv(block: str, label: str) -> str:
    pattern = rf"(?im)^\s*[-*•]?\s*\**{re.escape(label)}\s*:\**\s*(.+?)\s*$"
    m = re.search(pattern, block)
    if not m:
        return ""
    val = m.group(1).strip()
    # Strip stray leading/trailing bold markers if Docs moved colon inside **
    return val.strip("*").strip()


def markdown_to_short_script(
    text: str,
    *,
    fallback_job_id: str,
    fallback_version: int = 1,
) -> ShortScript:
    """Parse an edited Short Script Google Doc (Markdown or raw JSON) back into a ShortScript."""
    cleaned = clean_exported_markdown(text)
    stripped = cleaned.strip()

    # Allow raw JSON directly if the author pasted/edited JSON in the Doc
    if stripped.startswith("{"):
        raw = json.loads(stripped)
        raw.setdefault("job_id", fallback_job_id)
        raw.setdefault("version", fallback_version)
        return ShortScript.model_validate(raw)

    # Split header metadata from ## Scene N blocks
    scene_splits = list(re.finditer(r"(?im)^#{1,3}\s*Scene\s+(\d+)\b.*$", cleaned))
    if not scene_splits:
        raise ValueError(
            "Could not find any '## Scene N' sections in the Short Script Google Doc. "
            "Keep headings formatted as '## Scene 1', '## Scene 2', etc."
        )

    header_block = cleaned[: scene_splits[0].start()]
    title_match = re.search(r"(?im)^#\s*(?:Short Script\s*:\s*)?(.+?)\s*$", header_block)
    title = title_match.group(1).strip() if title_match else f"{fallback_job_id} Short"

    job_id = _extract_kv(header_block, "Job ID") or fallback_job_id
    ver_str = _extract_kv(header_block, "Version").lstrip("vV")
    version = int(ver_str) if ver_str.isdigit() else fallback_version
    hook = _extract_kv(header_block, "Hook")
    cta = _extract_kv(header_block, "CTA") or "Read the full newsletter issue linked below."
    realistic_raw = _extract_kv(header_block, "Realistic AI Visuals").lower()
    realistic = realistic_raw in {"true", "yes", "1"}

    scenes: list[Scene] = []
    valid_vtypes = {"ai_animated", "ai_image", "chart", "diagram", "photo"}
    valid_sfx = {"none", "whoosh", "pop", "chart_tick", "ding"}

    for idx, match in enumerate(scene_splits):
        sid = int(match.group(1))
        start = match.end()
        end = scene_splits[idx + 1].start() if idx + 1 < len(scene_splits) else len(cleaned)
        body = cleaned[start:end]

        vtype = _extract_kv(body, "Visual Type").lower()
        if vtype not in valid_vtypes:
            vtype = "ai_image"
        on_screen = _extract_kv(body, "On-Screen Text")[:90]
        sfx = _extract_kv(body, "SFX").lower()
        if sfx not in valid_sfx:
            sfx = "none"
        est_raw = _extract_kv(body, "Estimated Sec").rstrip("sS").strip()
        est_sec: float | None = None
        if est_raw:
            try:
                est_sec = float(est_raw)
            except ValueError:
                est_sec = None
        visual_prompt = _extract_kv(body, "Visual Prompt")
        narration = _extract_kv(body, "Narration")

        chart_spec: ChartSpec | None = None
        json_fence = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", body)
        if json_fence:
            try:
                chart_spec = ChartSpec.model_validate_json(json_fence.group(1))
            except Exception:
                chart_spec = None

        scenes.append(
            Scene(
                scene_id=sid,
                narration=narration,
                on_screen_text=on_screen or f"Scene {sid}",
                visual_type=vtype,  # type: ignore[arg-type]
                visual_prompt=visual_prompt,
                sfx=sfx,  # type: ignore[arg-type]
                chart_spec=chart_spec,
                estimated_sec=est_sec,
            )
        )

    if not hook and scenes:
        hook = scenes[0].narration

    return ShortScript(
        job_id=job_id,
        title=title,
        hook=hook,
        scenes=scenes,
        cta=cta,
        realistic_ai_visuals=realistic,
        version=version,
    )


# ---------------------------------------------------------------------------
# Drive Google Doc Push & Pull
# ---------------------------------------------------------------------------


def _upsert_google_doc(service: Any, parent_id: str, title: str, md_content: str) -> dict[str, str]:
    """Create or update a native Google Doc from Markdown content and return id + webViewLink."""
    from googleapiclient.http import MediaInMemoryUpload

    html_bytes = markdown_to_simple_html(md_content).encode("utf-8")
    media = MediaInMemoryUpload(html_bytes, mimetype="text/html", resumable=False)

    existing_id = _find_drive_child(service, parent_id, title, is_folder=False)
    if existing_id:
        updated = (
            service.files()
            .update(fileId=existing_id, media_body=media, fields="id,name,webViewLink")
            .execute()
        )
        return {
            "doc_id": str(updated["id"]),
            "title": str(updated.get("name", title)),
            "url": str(updated.get("webViewLink", f"https://docs.google.com/document/d/{updated['id']}/edit")),
        }

    meta = {
        "name": title,
        "mimeType": GOOGLE_DOC_MIME,
        "parents": [parent_id],
    }
    created = (
        service.files()
        .create(body=meta, media_body=media, fields="id,name,webViewLink")
        .execute()
    )
    return {
        "doc_id": str(created["id"]),
        "title": str(created.get("name", title)),
        "url": str(created.get("webViewLink", f"https://docs.google.com/document/d/{created['id']}/edit")),
    }


def _export_google_doc_markdown(service: Any, doc_id: str) -> str:
    """Export a Google Doc as Markdown (falling back to plain text if needed)."""
    for mime in ("text/markdown", "text/plain"):
        try:
            raw = service.files().export(fileId=doc_id, mimeType=mime).execute()
            if isinstance(raw, bytes):
                return raw.decode("utf-8", errors="replace")
            return str(raw)
        except Exception:
            continue
    raise RuntimeError(f"Failed to export Google Doc {doc_id} from Google Drive.")


def register_job_doc(
    job_id: str,
    kind: str,
    *,
    doc_id: str,
    url: str,
    title: str,
    version: int,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Record a Google Doc ID/URL in jobs/<job_id>/job.json under `docs.<kind>`."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    docs_block = job_data.setdefault("docs", {})
    entry = {
        "doc_id": doc_id,
        "url": url,
        "title": title,
        "version": version,
        "pushed_at": _utc_now(),
    }
    docs_block[kind] = entry
    versions_list = docs_block.setdefault(f"{kind}_versions", [])
    if not any(v.get("doc_id") == doc_id for v in versions_list):
        versions_list.append(entry)
    jobs.save_job(job_data, jobs_root=jobs_root)
    return entry


def push_newsletter_doc(
    job_id: str,
    *,
    version: int | None = None,
    jobs_root: Path | None = None,
    drive_jobs_folder_id: str | None = None,
    service: Any | None = None,
) -> dict[str, Any] | None:
    """Upload jobs/<job_id>/article.md to Google Drive as a versioned native Google Doc."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    article_path = job_dir / "article.md"
    if not article_path.exists():
        raise FileNotFoundError(f"Missing {article_path}. Run draft_newsletter first.")

    svc = service or _build_drive_service(write=True)
    root_folder_id = _resolve_drive_jobs_folder_id(drive_jobs_folder_id)
    if svc is None or not root_folder_id:
        return None

    if version is None:
        meta_path = job_dir / "newsletter_meta.json"
        if meta_path.exists():
            try:
                version = int(json.loads(meta_path.read_text(encoding="utf-8")).get("version", 1))
            except Exception:
                version = 1
        else:
            version = 1

    job_folder_id = _ensure_drive_subfolder(svc, root_folder_id, job_id)
    title = f"{job_id}_Newsletter_v{version}"
    doc_info = _upsert_google_doc(svc, job_folder_id, title, article_path.read_text(encoding="utf-8"))
    return register_job_doc(
        job_id,
        "newsletter",
        doc_id=doc_info["doc_id"],
        url=doc_info["url"],
        title=doc_info["title"],
        version=version,
        jobs_root=jobs_root,
    )


def push_short_doc(
    job_id: str,
    *,
    version: int | None = None,
    jobs_root: Path | None = None,
    drive_jobs_folder_id: str | None = None,
    service: Any | None = None,
) -> dict[str, Any] | None:
    """Upload jobs/<job_id>/short.json to Google Drive as a versioned editable Google Doc."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    short_path = job_dir / "short.json"
    if not short_path.exists():
        raise FileNotFoundError(f"Missing {short_path}. Run draft_short first.")

    script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
    ver = version if version is not None else script.version

    svc = service or _build_drive_service(write=True)
    root_folder_id = _resolve_drive_jobs_folder_id(drive_jobs_folder_id)
    if svc is None or not root_folder_id:
        return None

    job_folder_id = _ensure_drive_subfolder(svc, root_folder_id, job_id)
    title = f"{job_id}_Short_v{ver}"
    doc_info = _upsert_google_doc(svc, job_folder_id, title, short_script_to_markdown(script))
    return register_job_doc(
        job_id,
        "short",
        doc_id=doc_info["doc_id"],
        url=doc_info["url"],
        title=doc_info["title"],
        version=ver,
        jobs_root=jobs_root,
    )


def _next_local_version(job_dir: Path, prefix: str, suffix: str) -> int:
    existing = sorted(job_dir.glob(f"{prefix}*{suffix}"))
    nums = [
        int(p.stem.replace(prefix, ""))
        for p in existing
        if p.stem.replace(prefix, "").isdigit()
    ]
    return (max(nums) + 1) if nums else 1


def pull_newsletter_doc(
    job_id: str,
    *,
    doc_id: str | None = None,
    jobs_root: Path | None = None,
    service: Any | None = None,
) -> dict[str, Any]:
    """Pull live edits from the Newsletter Google Doc into jobs/<job_id>/article.md."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    nl_doc = job_data.get("docs", {}).get("newsletter", {})
    target_doc_id = (doc_id or nl_doc.get("doc_id", "")).strip()
    if not target_doc_id:
        raise ValueError(f"No Newsletter Google Doc registered for {job_id}. Run push-docs first.")

    svc = service or _build_drive_service(write=False)
    if svc is None:
        raise FileNotFoundError("Google Drive credentials missing. Run `marginnotes auth-drive` first.")

    exported = clean_exported_markdown(_export_google_doc_markdown(svc, target_doc_id))
    article_path = job_dir / "article.md"
    previous = article_path.read_text(encoding="utf-8") if article_path.exists() else ""

    changed = exported.strip() != previous.strip()
    new_version = int(nl_doc.get("version", 1))
    if changed:
        # Archive previous version if not already saved identically
        prev_ver = _next_local_version(job_dir, "article_v", ".md")
        if previous:
            latest_ver_path = job_dir / f"article_v{max(1, prev_ver - 1)}.md"
            if not latest_ver_path.exists() or latest_ver_path.read_text(encoding="utf-8").strip() != previous.strip():
                (job_dir / f"article_v{prev_ver}.md").write_text(previous, encoding="utf-8")
                prev_ver += 1
        new_version = prev_ver
        article_path.write_text(exported, encoding="utf-8")
        (job_dir / f"article_v{new_version}.md").write_text(exported, encoding="utf-8")

        job_data.setdefault("docs", {}).setdefault("newsletter", {}).update(
            {
                "last_pulled_at": _utc_now(),
                "local_version": new_version,
                "article_hash": jobs.compute_input_hash(exported),
            }
        )
        jobs.save_job(job_data, jobs_root=jobs_root)

    return {
        "job_id": job_id,
        "kind": "newsletter",
        "doc_id": target_doc_id,
        "doc_url": nl_doc.get("url", f"https://docs.google.com/document/d/{target_doc_id}/edit"),
        "changed": changed,
        "version": new_version,
        "word_count": len(exported.split()),
        "path": str(article_path),
    }


def pull_short_doc(
    job_id: str,
    *,
    doc_id: str | None = None,
    jobs_root: Path | None = None,
    service: Any | None = None,
) -> dict[str, Any]:
    """Pull live edits from the Short Script Google Doc into jobs/<job_id>/short.json."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    sh_doc = job_data.get("docs", {}).get("short", {})
    target_doc_id = (doc_id or sh_doc.get("doc_id", "")).strip()
    if not target_doc_id:
        raise ValueError(f"No Short Script Google Doc registered for {job_id}. Run push-docs first.")

    svc = service or _build_drive_service(write=False)
    if svc is None:
        raise FileNotFoundError("Google Drive credentials missing. Run `marginnotes auth-drive` first.")

    exported = _export_google_doc_markdown(svc, target_doc_id)
    current_ver = int(sh_doc.get("version", 1))
    parsed = markdown_to_short_script(exported, fallback_job_id=job_id, fallback_version=current_ver)

    short_path = job_dir / "short.json"
    previous = short_path.read_text(encoding="utf-8") if short_path.exists() else ""
    new_serialized = parsed.model_dump_json(indent=2) + "\n"

    changed = new_serialized.strip() != previous.strip()
    new_version = parsed.version
    if changed:
        prev_ver = _next_local_version(job_dir, "short_v", ".json")
        if previous:
            latest_ver_path = job_dir / f"short_v{max(1, prev_ver - 1)}.json"
            if not latest_ver_path.exists() or latest_ver_path.read_text(encoding="utf-8").strip() != previous.strip():
                (job_dir / f"short_v{prev_ver}.json").write_text(previous, encoding="utf-8")
                prev_ver += 1
        new_version = prev_ver
        parsed.version = new_version
        new_serialized = parsed.model_dump_json(indent=2) + "\n"
        short_path.write_text(new_serialized, encoding="utf-8")
        (job_dir / f"short_v{new_version}.json").write_text(new_serialized, encoding="utf-8")

        job_data.setdefault("docs", {}).setdefault("short", {}).update(
            {
                "last_pulled_at": _utc_now(),
                "local_version": new_version,
                "short_hash": jobs.compute_input_hash(new_serialized),
            }
        )
        jobs.save_job(job_data, jobs_root=jobs_root)

    return {
        "job_id": job_id,
        "kind": "short",
        "doc_id": target_doc_id,
        "doc_url": sh_doc.get("url", f"https://docs.google.com/document/d/{target_doc_id}/edit"),
        "changed": changed,
        "version": new_version,
        "estimated_sec": parsed.estimated_total_sec,
        "scene_count": len(parsed.scenes),
        "path": str(short_path),
    }


def sync_job_docs_from_drive(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    service: Any | None = None,
) -> dict[str, Any]:
    """Pull live edits for both Newsletter and Short Script Google Docs (whichever are registered)."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    docs_block = job_data.get("docs", {})
    results: dict[str, Any] = {"job_id": job_id, "newsletter": None, "short": None}

    if docs_block.get("newsletter", {}).get("doc_id"):
        results["newsletter"] = pull_newsletter_doc(job_id, jobs_root=jobs_root, service=service)
    if docs_block.get("short", {}).get("doc_id"):
        results["short"] = pull_short_doc(job_id, jobs_root=jobs_root, service=service)
    return results
