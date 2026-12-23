"""Unit tests for Pydantic models, 60-90s Short bounds, fact-check extraction, and revision archiving (Step 1.32)."""

from __future__ import annotations

from pathlib import Path

import pytest

from marginnotes.factcheck import extract_claims_deterministic
from marginnotes.models import ChartSpec, NewsletterDraft, Scene, ShortScript
from marginnotes.revise import archive_existing_draft


def _make_scene(scene_id: int, word_count: int) -> Scene:
    narration = " ".join(["word"] * word_count)
    return Scene(
        scene_id=scene_id,
        narration=narration,
        on_screen_text=f"Scene {scene_id}",
        visual_type="ai_image",
    )


def test_short_script_duration_bounds() -> None:
    # 7 scenes x 25 words = 175 words / 2.55 wps ~= 68.6s (valid 55-90s)
    scenes = [_make_scene(i, 25) for i in range(1, 8)]
    script = ShortScript(job_id="MN-001", title="Test Short", hook="Hook line", scenes=scenes)
    assert 55.0 <= script.estimated_total_sec <= 90.0
    assert script.check_duration_bounds(55.0, 90.0) is True

    # Too short (< 55s)
    short_scenes = [_make_scene(i, 10) for i in range(1, 4)]
    too_short = ShortScript(job_id="MN-002", title="Too Short", hook="Hook", scenes=short_scenes)
    assert too_short.check_duration_bounds(55.0, 90.0) is False

    # Too long (> 90s)
    long_scenes = [_make_scene(i, 45) for i in range(1, 8)]
    too_long = ShortScript(job_id="MN-003", title="Too Long", hook="Hook", scenes=long_scenes)
    assert too_long.check_duration_bounds(55.0, 90.0) is False


def test_chart_spec_validates_lengths() -> None:
    spec = ChartSpec(title="UPI Growth", labels=["2022", "2023"], values=[10.0, 18.5])
    assert len(spec.labels) == 2

    with pytest.raises(ValueError):
        ChartSpec(title="Broken", labels=["2022", "2023"], values=[10.0])


def test_newsletter_word_count() -> None:
    draft = NewsletterDraft(
        job_id="MN-001",
        title="Headline",
        thesis="Clear thesis",
        markdown_body=" ".join(["analysis"] * 1200),
    )
    assert draft.word_count == 1200


def test_deterministic_claim_extraction() -> None:
    text = (
        "UPI processed 14 billion transactions in 2024 according to NPCI. "
        "This is a purely qualitative sentence without numbers. "
        "Margins fell by 12.5% while subsidies exceeded ₹1,500 crore."
    )
    claims = extract_claims_deterministic(text)
    assert len(claims) == 2
    assert "14 billion" in claims[0]
    assert "12.5%" in claims[1]


def test_revision_archiving_v1_v2(tmp_path: Path) -> None:
    article = tmp_path / "article.md"
    article.write_text("# Draft v1 content\n", encoding="utf-8")

    v1 = archive_existing_draft(tmp_path, "article.md", "article_v", ".md")
    assert v1 is not None and v1.name == "article_v1.md"
    assert v1.read_text(encoding="utf-8") == "# Draft v1 content\n"

    # Archiving identical content does not create duplicate v2
    v1_again = archive_existing_draft(tmp_path, "article.md", "article_v", ".md")
    assert v1_again is not None and v1_again.name == "article_v1.md"

    # Modifying content creates v2 cleanly
    article.write_text("# Draft v2 revised content\n", encoding="utf-8")
    v2 = archive_existing_draft(tmp_path, "article.md", "article_v", ".md")
    assert v2 is not None and v2.name == "article_v2.md"
    assert v2.read_text(encoding="utf-8") == "# Draft v2 revised content\n"
