"""Tests for persistent topic preference memory and Control Panel pruning."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from marginnotes.suggest_topics import next_topic_id
from marginnotes.topic_memory import (
    build_preference_prompt_block,
    get_all_known_titles,
    get_highest_topic_num,
    load_topic_history,
    record_topics,
    sync_and_prune_sheet,
)


class _FakeSheetClient:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = list(rows)

    def get_topics(self, status: str | None = None) -> list[dict[str, Any]]:
        if status is None:
            return list(self.rows)
        return [r for r in self.rows if str(r.get("Status", "")).strip().lower() == status.strip().lower()]

    def remove_topics_by_status(self, statuses: set[str] | list[str]) -> list[dict[str, Any]]:
        targets = {s.strip().lower() for s in statuses}
        removed = [r for r in self.rows if str(r.get("Status", "")).strip().lower() in targets]
        self.rows = [r for r in self.rows if str(r.get("Status", "")).strip().lower() not in targets]
        return removed


def test_sync_and_prune_archives_discarded_and_keeps_approved(tmp_path: Path) -> None:
    history_file = tmp_path / "topic_history.json"
    client = _FakeSheetClient(
        [
            {"ID": "MN-001", "Topic": "Dry Policy Story", "Angle": "Tech", "Status": "Suggested"},
            {"ID": "MN-002", "Topic": "Another Skipped Topic", "Angle": "Finance", "Status": "Discarded"},
            {"ID": "MN-003", "Topic": "Why do Indians lack empathy?", "Angle": "Society & Culture", "Status": "In Progress"},
        ]
    )

    summary = sync_and_prune_sheet(client, history_path=history_file)
    assert summary["approved_recorded"] == 1
    assert summary["discarded_removed"] == 2
    assert summary["kept_count"] == 1
    assert [r["ID"] for r in client.get_topics()] == ["MN-003"]

    history = load_topic_history(history_file)
    assert len(history["approved"]) == 1
    assert len(history["discarded"]) == 2
    assert history["highest_id_num"] == 3
    assert set(get_all_known_titles(history)) == {
        "Dry Policy Story",
        "Another Skipped Topic",
        "Why do Indians lack empathy?",
    }

    # Next ID never collides with pruned IDs
    min_num = get_highest_topic_num(history, client.get_topics())
    assert next_topic_id(client.get_topics(), min_num=min_num) == "MN-004"

    # Preference prompt includes both positive and negative signals
    block = build_preference_prompt_block(history)
    assert "[APPROVED] Why do Indians lack empathy?" in block
    assert "[DISCARDED] Dry Policy Story" in block


def test_record_topics_promotes_discarded_to_approved_and_never_downgrades(tmp_path: Path) -> None:
    history_file = tmp_path / "topic_history.json"
    record_topics([{"ID": "MN-010", "Topic": "Civic Trust in Cities", "Status": "Suggested"}], "discarded", history_file)
    record_topics([{"ID": "MN-010", "Topic": "Civic Trust in Cities", "Status": "Selected"}], "approved", history_file)

    history = load_topic_history(history_file)
    assert len(history["approved"]) == 1
    assert len(history["discarded"]) == 0

    # Attempting to record an already-approved topic as discarded is ignored
    record_topics([{"ID": "MN-010", "Topic": "Civic Trust in Cities", "Status": "Discarded"}], "discarded", history_file)
    history = load_topic_history(history_file)
    assert len(history["approved"]) == 1
    assert len(history["discarded"]) == 0
