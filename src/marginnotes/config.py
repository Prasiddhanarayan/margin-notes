"""Configuration loader for Margin Notes (config.yaml + .env)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config.yaml"


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load config.yaml and populate environment variables from .env."""
    load_dotenv(REPO_ROOT / ".env")
    path = config_path or DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return data


def resolve_repo_path(relative_or_abs: str | Path) -> Path:
    """Resolve a path relative to the repository root unless already absolute."""
    p = Path(relative_or_abs)
    return p if p.is_absolute() else REPO_ROOT / p


def get_env(name: str, default: str = "") -> str:
    """Read an environment variable (loading .env if needed)."""
    load_dotenv(REPO_ROOT / ".env")
    return os.getenv(name, default).strip()
