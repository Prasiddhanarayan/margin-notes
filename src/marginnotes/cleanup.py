"""Automated version & storage retention cleanup for Margin Notes.

Keeps local disk (`jobs/<JOB_ID>/`) and Google Drive (`AI portfolio/Margin Notes/jobs/<JOB_ID>/`)
compact by pruning superseded versioned drafts (`article_v*.md`, `short_v*.json`, and older
Google Docs) while always preserving the active working files (`article.md`, `short.json`)
and the latest `keep` archived version(s).

Older Google Docs are moved into the configured `AI portfolio/Trash` Drive folder
(`retention.drive_trash_folder_id` in config.yaml) rather than left cluttering job folders.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.config import load_config


def _retention_config() -> dict[str, Any]:
    cfg = load_config()
    ret = cfg.get("retention", {})
    return {
        "keep_local_versions": max(0, int(ret.get("keep_local_versions", 1))),
        "keep_drive_doc_versions": max(0, int(ret.get("keep_drive_doc_versions", 1))),
        "drive_trash_folder_id": str(ret.get("drive_trash_folder_id", "")).strip(),
        "clean_intermediate_media_after_render": bool(ret.get("clean_intermediate_media_after_render", True)),
    }


def _sorted_version_files(job_dir: Path, prefix: str, suffix: str) -> list[tuple[int, Path]]:
    items: list[tuple[int, Path]] = []
    for p in job_dir.glob(f"{prefix}*{suffix}"):
        stem = p.stem.replace(prefix, "")
        if stem.isdigit():
            items.append((int(stem), p))
    items.sort(key=lambda x: x[0])
    return items


def prune_local_versions(
    job_id: str,
    *,
    keep: int | None = None,
    include_intermediate_media: bool = False,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Delete superseded local `article_v*.md` and `short_v*.json` files, keeping the newest `keep`."""
    ret = _retention_config()
    keep_n = ret["keep_local_versions"] if keep is None else max(0, int(keep))
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    if not job_dir.exists():
        return {"job_id": job_id, "removed_files": [], "bytes_freed": 0}

    removed: list[str] = []
    bytes_freed = 0

    for prefix, suffix in (("article_v", ".md"), ("short_v", ".json")):
        versioned = _sorted_version_files(job_dir, prefix, suffix)
        to_remove = versioned[:-keep_n] if keep_n > 0 else versioned
        for _, path in to_remove:
            try:
                size = path.stat().st_size
                path.unlink()
                removed.append(path.name)
                bytes_freed += size
            except OSError:
                pass

    if include_intermediate_media and (job_dir / "short.mp4").exists():
        for rel in ("tmp", "frames", "concat_list.txt"):
            target = job_dir / rel
            if not target.exists():
                continue
            try:
                if target.is_dir():
                    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
                    shutil.rmtree(target)
                else:
                    size = target.stat().st_size
                    target.unlink()
                removed.append(rel)
                bytes_freed += size
            except OSError:
                pass

    return {
        "job_id": job_id,
        "keep": keep_n,
        "removed_files": removed,
        "bytes_freed": bytes_freed,
    }


def _move_drive_file_to_trash_folder(service: Any, file_id: str, trash_folder_id: str) -> None:
    """Move a Drive file into the configured Trash folder, or mark it trashed if no folder ID is set."""
    if trash_folder_id:
        meta = service.files().get(fileId=file_id, fields="parents").execute()
        prev_parents = ",".join(meta.get("parents", []))
        kwargs: dict[str, Any] = {
            "fileId": file_id,
            "addParents": trash_folder_id,
            "fields": "id,parents",
        }
        if prev_parents:
            kwargs["removeParents"] = prev_parents
        service.files().update(**kwargs).execute()
    else:
        service.files().update(fileId=file_id, body={"trashed": True}, fields="id,trashed").execute()


def prune_drive_doc_versions(
    job_id: str,
    *,
    keep: int | None = None,
    jobs_root: Path | None = None,
    service: Any | None = None,
    trash_folder_id: str | None = None,
) -> dict[str, Any]:
    """Move superseded versioned Google Docs for `job_id` into AI portfolio/Trash, keeping newest `keep`."""
    ret = _retention_config()
    keep_n = ret["keep_drive_doc_versions"] if keep is None else max(0, int(keep))
    target_trash = ret["drive_trash_folder_id"] if trash_folder_id is None else trash_folder_id

    job_file = jobs.get_job_file(job_id, jobs_root=jobs_root)
    if not job_file.exists():
        return {"job_id": job_id, "pruned_docs": [], "skipped_reason": "job.json not found"}

    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    docs_block = job_data.get("docs", {})
    if not docs_block:
        return {"job_id": job_id, "pruned_docs": []}

    from marginnotes.docs_sync import _build_drive_service

    svc = service or _build_drive_service(write=True)
    pruned: list[dict[str, Any]] = []
    errors: list[str] = []
    mutated = False

    for kind in ("newsletter", "short"):
        versions_key = f"{kind}_versions"
        versions: list[dict[str, Any]] = list(docs_block.get(versions_key, []))
        if len(versions) <= keep_n:
            continue

        # Sort by version ascending and never prune the currently active doc_id
        active_id = str(docs_block.get(kind, {}).get("doc_id", "")).strip()
        versions.sort(key=lambda v: int(v.get("version", 0)))
        candidates = versions[:-keep_n] if keep_n > 0 else versions
        kept = [v for v in versions if v not in candidates or str(v.get("doc_id", "")).strip() == active_id]
        to_prune = [v for v in candidates if str(v.get("doc_id", "")).strip() != active_id]

        if not to_prune:
            continue

        for entry in to_prune:
            doc_id = str(entry.get("doc_id", "")).strip()
            if not doc_id:
                continue
            if svc is not None:
                try:
                    _move_drive_file_to_trash_folder(svc, doc_id, target_trash)
                    pruned.append({"kind": kind, "doc_id": doc_id, "title": entry.get("title", "")})
                    mutated = True
                except Exception as exc:
                    errors.append(f"{entry.get('title', doc_id)}: {exc}")
                    kept.append(entry)
            else:
                errors.append(f"No Drive OAuth client available to move {entry.get('title', doc_id)}")
                kept.append(entry)

        docs_block[versions_key] = kept

    if mutated:
        job_data["docs"] = docs_block
        jobs.save_job(job_data, jobs_root=jobs_root)

    return {
        "job_id": job_id,
        "keep": keep_n,
        "pruned_docs": pruned,
        "errors": errors,
    }


def prune_job_storage(
    job_id: str,
    *,
    keep_local: int | None = None,
    keep_drive: int | None = None,
    include_intermediate_media: bool = False,
    jobs_root: Path | None = None,
    drive_service: Any | None = None,
) -> dict[str, Any]:
    """Run both local version cleanup and Google Drive old-Doc cleanup for a job."""
    local_res = prune_local_versions(
        job_id,
        keep=keep_local,
        include_intermediate_media=include_intermediate_media,
        jobs_root=jobs_root,
    )
    drive_res = prune_drive_doc_versions(
        job_id,
        keep=keep_drive,
        jobs_root=jobs_root,
        service=drive_service,
    )
    return {
        "job_id": job_id,
        "local": local_res,
        "drive": drive_res,
    }


def prune_all_jobs(
    *,
    keep_local: int | None = None,
    keep_drive: int | None = None,
    include_intermediate_media: bool = False,
    jobs_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Run version & storage cleanup across every job folder in jobs/."""
    root = jobs_root if jobs_root is not None else jobs.DEFAULT_JOBS_ROOT
    if not root.exists():
        return []
    results: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "job.json").exists():
            results.append(
                prune_job_storage(
                    child.name,
                    keep_local=keep_local,
                    keep_drive=keep_drive,
                    include_intermediate_media=include_intermediate_media,
                    jobs_root=root,
                )
            )
    return results
