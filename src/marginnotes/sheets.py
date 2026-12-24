"""Google Sheets Control Panel client for Margin Notes.

Wraps gspread with Service Account auth (secrets/sa.json) and automatic retry
on transient 429/5xx Google Sheets API errors. Supports all four Control Panel
tabs: Topics, Drafts, Log, and Subscribers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import gspread
from gspread.exceptions import APIError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from marginnotes.config import get_env, resolve_repo_path

TOPICS_TAB = "Topics"
DRAFTS_TAB = "Drafts"
LOG_TAB = "Log"
SUBSCRIBERS_TAB = "Subscribers"

BOOLEAN_TOPIC_COLUMNS = {
    "Revise Newsletter",
    "Revise Short",
    "Approve Newsletter",
    "Approve Short",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _is_retryable_api_error(exc: BaseException) -> bool:
    """Retry transient 429 rate-limit and 5xx server errors from Sheets API."""
    if isinstance(exc, APIError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return status in {429, 500, 502, 503, 504}
    return False


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().upper() in {"TRUE", "1", "YES"}


_sheets_retry = retry(
    retry=retry_if_exception(_is_retryable_api_error),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=1, max=16),
    reraise=True,
)


class ControlPanelClient:
    """High-level read/write wrapper around the Margin Notes Control Panel Sheet."""

    def __init__(
        self,
        sheet_id: str | None = None,
        sa_json_path: str | Path | None = None,
    ) -> None:
        self.sheet_id = (sheet_id or get_env("GOOGLE_SHEET_ID")).strip()
        if not self.sheet_id:
            raise ValueError("GOOGLE_SHEET_ID is not set in environment or argument.")

        sa_raw = sa_json_path or get_env("GOOGLE_SA_JSON_PATH", "secrets/sa.json")
        self.sa_path = resolve_repo_path(sa_raw)
        if not self.sa_path.exists():
            raise FileNotFoundError(f"Service Account JSON not found at {self.sa_path}")

        self._gc = gspread.service_account(filename=str(self.sa_path))
        self._spreadsheet = self._open_spreadsheet()

    @_sheets_retry
    def _open_spreadsheet(self) -> gspread.Spreadsheet:
        return self._gc.open_by_key(self.sheet_id)

    @_sheets_retry
    def _worksheet(self, tab_name: str) -> gspread.Worksheet:
        return self._spreadsheet.worksheet(tab_name)

    @_sheets_retry
    def _get_all_values(self, tab_name: str) -> list[list[str]]:
        return self._worksheet(tab_name).get_all_values()

    @_sheets_retry
    def _append_row(self, tab_name: str, values: list[Any]) -> None:
        self._worksheet(tab_name).append_row(values, value_input_option="USER_ENTERED")

    @_sheets_retry
    def _update_cells(self, tab_name: str, cells: list[gspread.Cell]) -> None:
        self._worksheet(tab_name).update_cells(cells, value_input_option="USER_ENTERED")

    # ------------------------------------------------------------------
    # Topics tab
    # ------------------------------------------------------------------
    def get_topics(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return all non-empty rows from Topics, optionally filtered by Status."""
        rows = self._get_all_values(TOPICS_TAB)
        if not rows:
            return []
        headers = rows[0]
        records: list[dict[str, Any]] = []
        for idx, row in enumerate(rows[1:], start=2):
            rec: dict[str, Any] = {"_row": idx}
            for col_idx, header in enumerate(headers):
                raw_val = row[col_idx] if col_idx < len(row) else ""
                rec[header] = _to_bool(raw_val) if header in BOOLEAN_TOPIC_COLUMNS else raw_val
            if not str(rec.get("ID", "")).strip() and not str(rec.get("Topic", "")).strip():
                continue
            if status is None or rec.get("Status", "").strip().lower() == status.strip().lower():
                records.append(rec)
        return records

    def add_topic(
        self,
        job_id: str,
        topic: str,
        angle: str = "",
        sources: str = "",
        status: str = "Suggested",
    ) -> None:
        """Write a new topic into the first empty Topics row (preserving checkbox rows)."""
        row = [
            job_id,
            topic,
            angle,
            sources,
            status,
            "",      # Feedback
            False,   # Revise Newsletter
            False,   # Revise Short
            False,   # Approve Newsletter
            False,   # Approve Short
            "",      # Newsletter URL
            "",      # YouTube URL
        ]
        rows = self._get_all_values(TOPICS_TAB)
        headers = rows[0] if rows else []
        id_col = headers.index("ID") if "ID" in headers else 0
        topic_col = headers.index("Topic") if "Topic" in headers else 1

        target_row: int | None = None
        for idx, existing in enumerate(rows[1:], start=2):
            id_val = existing[id_col].strip() if id_col < len(existing) else ""
            topic_val = existing[topic_col].strip() if topic_col < len(existing) else ""
            if not id_val and not topic_val:
                target_row = idx
                break

        if target_row is not None:
            cells = [gspread.Cell(row=target_row, col=c + 1, value=v) for c, v in enumerate(row)]
            self._update_cells(TOPICS_TAB, cells)
        else:
            self._append_row(TOPICS_TAB, row)

    def update_topic(self, job_id: str, updates: dict[str, Any]) -> bool:
        """Update specific columns for the row matching job_id in Topics."""
        rows = self._get_all_values(TOPICS_TAB)
        if not rows:
            return False
        headers = rows[0]
        header_to_col = {h: i + 1 for i, h in enumerate(headers)}
        id_col = header_to_col.get("ID", 1) - 1

        target_row: int | None = None
        for idx, row in enumerate(rows[1:], start=2):
            if id_col < len(row) and row[id_col].strip() == job_id.strip():
                target_row = idx
                break
        if target_row is None:
            return False

        cells: list[gspread.Cell] = []
        for col_name, value in updates.items():
            if col_name not in header_to_col:
                raise KeyError(f"Unknown Topics column: {col_name!r}")
            cells.append(gspread.Cell(row=target_row, col=header_to_col[col_name], value=value))
        if cells:
            self._update_cells(TOPICS_TAB, cells)
        return True

    def remove_topics_by_status(self, statuses: set[str] | list[str]) -> list[dict[str, Any]]:
        """Remove Topics rows matching any status in `statuses`, compacting kept rows cleanly."""
        target_statuses = {str(s).strip().lower() for s in statuses}
        rows = self._get_all_values(TOPICS_TAB)
        if not rows:
            return []
        headers = rows[0]
        num_cols = len(headers)

        kept_raw: list[list[Any]] = []
        removed_records: list[dict[str, Any]] = []
        last_non_empty_row = 1

        for idx, row in enumerate(rows[1:], start=2):
            rec: dict[str, Any] = {"_row": idx}
            typed_row: list[Any] = []
            for col_idx, header in enumerate(headers):
                raw_val = row[col_idx] if col_idx < len(row) else ""
                val = _to_bool(raw_val) if header in BOOLEAN_TOPIC_COLUMNS else raw_val
                rec[header] = val
                typed_row.append(val)

            if not str(rec.get("ID", "")).strip() and not str(rec.get("Topic", "")).strip():
                continue

            last_non_empty_row = idx
            status_val = str(rec.get("Status", "")).strip().lower()
            is_approved_flag = bool(rec.get("Approve Newsletter") or rec.get("Approve Short"))
            if status_val in target_statuses and not is_approved_flag:
                removed_records.append(rec)
            else:
                kept_raw.append(typed_row)

        if not removed_records:
            return []

        blank_row: list[Any] = [
            False if header in BOOLEAN_TOPIC_COLUMNS else ""
            for header in headers
        ]

        cells: list[gspread.Cell] = []
        for offset, row_vals in enumerate(kept_raw):
            row_num = 2 + offset
            for col_idx in range(num_cols):
                cells.append(gspread.Cell(row=row_num, col=col_idx + 1, value=row_vals[col_idx]))

        for row_num in range(2 + len(kept_raw), last_non_empty_row + 1):
            for col_idx in range(num_cols):
                cells.append(gspread.Cell(row=row_num, col=col_idx + 1, value=blank_row[col_idx]))

        if cells:
            self._update_cells(TOPICS_TAB, cells)

        return removed_records

    def remove_topic(self, job_id: str) -> dict[str, Any] | None:
        """Remove a single Topics row by job_id, compacting remaining rows upward."""
        target = job_id.strip()
        if not target:
            return None
        rows = self._get_all_values(TOPICS_TAB)
        if not rows:
            return None
        headers = rows[0]
        num_cols = len(headers)

        kept_raw: list[list[Any]] = []
        removed: dict[str, Any] | None = None
        last_non_empty_row = 1

        for idx, row in enumerate(rows[1:], start=2):
            rec: dict[str, Any] = {"_row": idx}
            typed_row: list[Any] = []
            for col_idx, header in enumerate(headers):
                raw_val = row[col_idx] if col_idx < len(row) else ""
                val = _to_bool(raw_val) if header in BOOLEAN_TOPIC_COLUMNS else raw_val
                rec[header] = val
                typed_row.append(val)

            if not str(rec.get("ID", "")).strip() and not str(rec.get("Topic", "")).strip():
                continue

            last_non_empty_row = idx
            if str(rec.get("ID", "")).strip() == target and removed is None:
                removed = rec
            else:
                kept_raw.append(typed_row)

        if removed is None:
            return None

        blank_row: list[Any] = [
            False if header in BOOLEAN_TOPIC_COLUMNS else ""
            for header in headers
        ]

        cells: list[gspread.Cell] = []
        for offset, row_vals in enumerate(kept_raw):
            row_num = 2 + offset
            for col_idx in range(num_cols):
                cells.append(gspread.Cell(row=row_num, col=col_idx + 1, value=row_vals[col_idx]))

        for row_num in range(2 + len(kept_raw), last_non_empty_row + 1):
            for col_idx in range(num_cols):
                cells.append(gspread.Cell(row=row_num, col=col_idx + 1, value=blank_row[col_idx]))

        if cells:
            self._update_cells(TOPICS_TAB, cells)

        return removed

    # ------------------------------------------------------------------
    # Drafts tab
    # ------------------------------------------------------------------
    def get_drafts(self, job_id: str | None = None) -> list[dict[str, Any]]:
        """Return rows from Drafts, optionally filtered by job ID."""
        rows = self._get_all_values(DRAFTS_TAB)
        if not rows:
            return []
        headers = rows[0]
        records: list[dict[str, Any]] = []
        for idx, row in enumerate(rows[1:], start=2):
            if not any(cell.strip() for cell in row):
                continue
            rec: dict[str, Any] = {"_row": idx}
            for col_idx, header in enumerate(headers):
                rec[header] = row[col_idx] if col_idx < len(row) else ""
            if job_id is None or rec.get("ID", "").strip() == job_id.strip():
                records.append(rec)
        return records

    def append_draft(
        self,
        job_id: str,
        version: int | str,
        newsletter_link: str,
        short_summary: str,
        factcheck_flags: str = "",
    ) -> None:
        """Append a versioned draft entry to Drafts."""
        self._append_row(
            DRAFTS_TAB,
            [job_id, str(version), newsletter_link, short_summary, factcheck_flags, _utc_now()],
        )

    # ------------------------------------------------------------------
    # Log tab
    # ------------------------------------------------------------------
    def append_log(
        self,
        job_id: str,
        stage: str,
        status: str,
        runtime_min: float = 0.0,
        est_cost_inr: float = 0.0,
        message: str = "",
    ) -> None:
        """Append a run log entry to Log."""
        self._append_row(
            LOG_TAB,
            [
                _utc_now(),
                job_id,
                stage,
                status,
                round(float(runtime_min), 2),
                round(float(est_cost_inr), 2),
                message,
            ],
        )

    # ------------------------------------------------------------------
    # Subscribers tab
    # ------------------------------------------------------------------
    def get_subscribers(self, active_only: bool = True) -> list[dict[str, Any]]:
        """Return subscriber records from Subscribers tab."""
        rows = self._get_all_values(SUBSCRIBERS_TAB)
        if not rows:
            return []
        headers = rows[0]
        records: list[dict[str, Any]] = []
        for idx, row in enumerate(rows[1:], start=2):
            if not any(cell.strip() for cell in row):
                continue
            rec: dict[str, Any] = {"_row": idx}
            for col_idx, header in enumerate(headers):
                raw_val = row[col_idx] if col_idx < len(row) else ""
                rec[header] = _to_bool(raw_val) if header == "Active" else raw_val
            if not active_only or rec.get("Active", True):
                records.append(rec)
        return records

    def add_subscriber(self, email: str, name: str = "") -> bool:
        """Add a subscriber if not already present (case-insensitive). Returns True if added."""
        normalized = email.strip().lower()
        if not normalized or "@" not in normalized:
            raise ValueError(f"Invalid email address: {email!r}")

        existing = self.get_subscribers(active_only=False)
        for rec in existing:
            if rec.get("Email", "").strip().lower() == normalized:
                if not rec.get("Active", False):
                    self._update_cells(
                        SUBSCRIBERS_TAB,
                        [gspread.Cell(row=rec["_row"], col=4, value=True)],
                    )
                return False

        self._append_row(SUBSCRIBERS_TAB, [normalized, name.strip(), _utc_now(), True])
        return True

    def remove_subscriber(self, email: str) -> bool:
        """Soft-remove a subscriber by setting Active=FALSE."""
        normalized = email.strip().lower()
        existing = self.get_subscribers(active_only=False)
        for rec in existing:
            if rec.get("Email", "").strip().lower() == normalized:
                self._update_cells(
                    SUBSCRIBERS_TAB,
                    [gspread.Cell(row=rec["_row"], col=4, value=False)],
                )
                return True
        return False
