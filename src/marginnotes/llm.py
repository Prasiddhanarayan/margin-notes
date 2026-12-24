"""Shared Gemini API helper for Margin Notes with JSON parsing and usage tracking."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

from marginnotes.config import get_env, load_config


class MissingAPIKeyError(RuntimeError):
    """Raised when GEMINI_API_KEY is missing from .env."""


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def as_json(self) -> Any:
        cleaned = self.text.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
        if fence:
            cleaned = fence.group(1).strip()
        return json.loads(cleaned)


def get_gemini_client() -> Any:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise MissingAPIKeyError(
            "GEMINI_API_KEY is empty. Add your Google AI Studio key to .env "
            "(copy .env.example to .env) and re-run."
        )
    from google import genai

    return genai.Client(api_key=api_key)


def generate_text(
    prompt: str,
    *,
    model: str | None = None,
    use_pro: bool = False,
    json_mode: bool = False,
    response_schema: Any | None = None,
    temperature: float | None = None,
) -> LLMResult:
    """Invoke Gemini and return text + token usage metadata."""
    cfg = load_config()
    gemini_cfg = cfg.get("gemini", {})
    chosen_model = (
        model
        or get_env("GEMINI_MODEL")
        or (gemini_cfg.get("pro_model") if use_pro else gemini_cfg.get("fast_model"))
        or "gemini-3.5-flash-lite"
    )
    temp = temperature if temperature is not None else float(gemini_cfg.get("temperature", 0.4))

    client = get_gemini_client()
    from google.genai import types

    config_kwargs: dict[str, Any] = {"temperature": temp}
    if json_mode or response_schema is not None:
        config_kwargs["response_mime_type"] = "application/json"
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema

    fallback_model = gemini_cfg.get("fallback_model", "gemini-2.5-flash")
    candidate_models = [chosen_model]
    if fallback_model and fallback_model != chosen_model:
        candidate_models.append(fallback_model)

    last_exc: Exception | None = None
    resp = None
    used_model = chosen_model
    for cand in candidate_models:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=cand,
                    contents=prompt,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                used_model = cand
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                msg = str(exc).upper()
                is_transient = any(code in msg for code in ("503", "429", "UNAVAILABLE", "OVERLOADED", "RESOURCE_EXHAUSTED"))
                if not is_transient:
                    raise
                if attempt < 2:
                    time.sleep(2 * (attempt + 1))
        if resp is not None:
            break

    if resp is None:
        assert last_exc is not None
        raise last_exc

    usage = getattr(resp, "usage_metadata", None)
    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
    completion_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
    return LLMResult(
        text=(resp.text or "").strip(),
        model=used_model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )
