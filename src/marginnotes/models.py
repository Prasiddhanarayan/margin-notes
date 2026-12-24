"""Pydantic v2 data schemas for Margin Notes (Step 1.24)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

WORDS_PER_SECOND = 2.55  # ~153 spoken words/minute natural English pace


class Topic(BaseModel):
    id: str = Field(..., min_length=1)
    topic: str = Field(..., min_length=3)
    angle: str = ""
    sources: list[str] = Field(default_factory=list)
    status: str = "Suggested"


class ResearchFact(BaseModel):
    claim: str
    metric_or_date: str = ""
    quote: str = ""
    source_url: str
    confidence: Literal["verified_fact", "reported_estimate", "open_hypothesis"] = "verified_fact"


class ChartSpec(BaseModel):
    title: str
    x_label: str = ""
    y_label: str = ""
    labels: list[str] = Field(default_factory=list)
    values: list[float] = Field(default_factory=list)
    source_url: str = ""
    chart_type: Literal["bar", "line"] = "bar"

    @model_validator(mode="after")
    def _check_matching_lengths(self) -> "ChartSpec":
        if len(self.labels) != len(self.values):
            raise ValueError("ChartSpec labels and values must have the same length.")
        return self


class ParallelExample(BaseModel):
    context: str
    similarity: str = ""
    difference: str = ""
    wikipedia_query: str = ""
    source_url: str = ""


class ResearchBrief(BaseModel):
    topic: str
    angle: str = ""
    thesis_candidates: list[str] = Field(default_factory=list)
    key_facts: list[ResearchFact] = Field(default_factory=list)
    mechanisms: list[str] = Field(default_factory=list)
    deep_origins: dict[str, list[str]] = Field(default_factory=dict)
    parallel_examples: list[ParallelExample] = Field(default_factory=list)
    improvement_suggestions: list[str] = Field(default_factory=list)
    counter_arguments: list[str] = Field(default_factory=list)
    chart_data_ideas: list[ChartSpec] = Field(default_factory=list)


class VisualSlot(BaseModel):
    slot_id: str
    kind: Literal["chart", "ai_image", "diagram", "photo"]
    caption: str
    prompt_or_query: str = ""
    chart_spec: ChartSpec | None = None

    @field_validator("prompt_or_query", mode="before")
    @classmethod
    def _coerce_prompt_or_query(cls, value: object) -> str:
        return "" if value is None else str(value)


class NewsletterDraft(BaseModel):
    job_id: str
    title: str
    subtitle: str = ""
    thesis: str
    markdown_body: str
    takeaways: list[str] = Field(default_factory=list)
    visual_slots: list[VisualSlot] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    version: int = 1

    @property
    def word_count(self) -> int:
        return len(self.markdown_body.split())


class Scene(BaseModel):
    scene_id: int = Field(..., ge=1)
    narration: str = Field(..., min_length=3)
    on_screen_text: str = Field(..., max_length=90)
    visual_type: Literal["ai_animated", "ai_image", "chart", "diagram", "photo"] = "ai_image"
    visual_prompt: str = ""
    sfx: Literal["none", "whoosh", "pop", "chart_tick", "ding"] = "none"
    chart_spec: ChartSpec | None = None
    estimated_sec: float | None = None

    @property
    def computed_duration_sec(self) -> float:
        if self.estimated_sec is not None and self.estimated_sec > 0:
            return round(self.estimated_sec, 2)
        words = len(self.narration.split())
        return round(max(2.0, words / WORDS_PER_SECOND), 2)


class ShortScript(BaseModel):
    job_id: str
    title: str
    hook: str
    scenes: list[Scene] = Field(..., min_length=3)
    cta: str = "Read the full newsletter issue linked below."
    realistic_ai_visuals: bool = False
    version: int = 1

    @field_validator("scenes")
    @classmethod
    def _validate_scene_ids(cls, scenes: list[Scene]) -> list[Scene]:
        ids = [s.scene_id for s in scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("Scene IDs must be unique.")
        return scenes

    @property
    def estimated_total_sec(self) -> float:
        return round(sum(s.computed_duration_sec for s in self.scenes), 2)

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.scenes)

    def check_duration_bounds(self, min_sec: float = 55.0, max_sec: float = 90.0) -> bool:
        total = self.estimated_total_sec
        return min_sec <= total <= max_sec


class FactCheckItem(BaseModel):
    claim: str
    location: Literal["newsletter", "short", "both"] = "newsletter"
    verdict: Literal["supported", "needs_citation", "unsupported", "contradicted"]
    evidence_note: str = ""
    source_url: str = ""


class FactCheckReport(BaseModel):
    job_id: str
    total_claims_checked: int = 0
    flagged_count: int = 0
    items: list[FactCheckItem] = Field(default_factory=list)
