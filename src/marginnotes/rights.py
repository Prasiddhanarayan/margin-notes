"""Automatic asset rights, attribution, and AI-disclosure logger (Step 1.43)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from marginnotes.config import REPO_ROOT


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_rights_log(job_dir: Path) -> dict[str, Any]:
    path = job_dir / "rights_log.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "job_id": job_dir.name,
        "realistic_ai": False,
        "contains_synthetic_media": False,
        "assets": [],
        "updated_at": _utc_now(),
    }


def log_asset_right(
    job_dir: Path,
    *,
    asset_path: str,
    asset_type: str,
    source: str,
    license_name: str,
    attribution: str = "",
    realistic_ai: bool = False,
) -> dict[str, Any]:
    """Append or update an asset entry inside jobs/<id>/rights_log.json."""
    job_dir.mkdir(parents=True, exist_ok=True)
    log = load_rights_log(job_dir)

    entry = {
        "asset_path": asset_path,
        "asset_type": asset_type,
        "source": source,
        "license": license_name,
        "attribution": attribution,
        "realistic_ai": bool(realistic_ai),
        "logged_at": _utc_now(),
    }

    # Replace existing entry for the same asset_path if regenerated
    log["assets"] = [a for a in log["assets"] if a.get("asset_path") != asset_path]
    log["assets"].append(entry)

    if any(a.get("realistic_ai") for a in log["assets"]):
        log["realistic_ai"] = True
        log["contains_synthetic_media"] = True

    log["updated_at"] = _utc_now()
    (job_dir / "rights_log.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    return log


def parse_policy_allowlist(policy_path: Path | None = None) -> dict[str, set[str]]:
    """Parse allowlisted filenames from docs/POLICY_AND_RIGHTS.md tables."""
    path = policy_path or (REPO_ROOT / "docs" / "POLICY_AND_RIGHTS.md")
    allowed: dict[str, set[str]] = {"music": set(), "sfx": set()}
    if not path.exists():
        return allowed

    section = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        low = line.lower()
        if "allowlisted royalty-free music" in low:
            section = "music"
            continue
        if "allowlisted cc0 sound effects" in low:
            section = "sfx"
            continue
        if line.startswith("## "):
            section = ""
            continue
        if section and line.startswith("|"):
            cols = [c.strip().strip("`") for c in line.strip("|").split("|")]
            if cols and cols[0] and not cols[0].startswith(("Filename", "---", ":---", "_(")):
                allowed[section].add(cols[0])
    return allowed
