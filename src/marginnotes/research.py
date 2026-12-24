"""Grounded source collector and Gemini key-fact extractor (Steps 1.21-1.22)."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from marginnotes import jobs
from marginnotes.llm import generate_text

USER_AGENT = "MarginNotesResearch/0.1 (+https://github.com/Prasiddhanarayan/margin-notes)"
MAX_ARTICLE_CHARS = 8000


def strip_html_to_text(raw_html: str) -> str:
    """Convert raw HTML into clean readable plain text without external BS4 dependency."""
    cleaned = re.sub(r"(?is)<(script|style|noscript|header|footer|nav)[^>]*>.*?</\1>", " ", raw_html)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def fetch_url_text(url: str, timeout: int = 12) -> dict[str, Any]:
    """Fetch a single source URL safely with timeout and HTML-to-text cleanup."""
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", resp.text)
        title = html.unescape(title_match.group(1)).strip() if title_match else url
        text = strip_html_to_text(resp.text)[:MAX_ARTICLE_CHARS]
        return {
            "url": url,
            "title": title,
            "text": text,
            "status": "ok",
            "source_type": "article",
        }
    except Exception as exc:
        return {
            "url": url,
            "title": url,
            "text": "",
            "status": f"error: {exc}",
            "source_type": "article",
        }


def fetch_wikipedia_summaries(topic: str, limit: int = 2, timeout: int = 10) -> list[dict[str, Any]]:
    """Query Wikipedia's free MediaWiki search + REST summary API for background context."""
    results: list[dict[str, Any]] = []
    try:
        search_url = (
            "https://en.wikipedia.org/w/api.php"
            f"?action=opensearch&search={quote(topic)}&limit={limit}&namespace=0&format=json"
        )
        resp = requests.get(search_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        titles = payload[1] if len(payload) > 1 else []
    except Exception:
        return results

    for title in titles[:limit]:
        try:
            summary_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(str(title).replace(' ', '_'))}"
            sresp = requests.get(summary_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            sresp.raise_for_status()
            data = sresp.json()
            page_url = data.get("content_urls", {}).get("desktop", {}).get("page", summary_url)
            extract = str(data.get("extract", "")).strip()
            if extract:
                results.append(
                    {
                        "url": page_url,
                        "title": str(data.get("title", title)),
                        "text": extract[:MAX_ARTICLE_CHARS],
                        "status": "ok",
                        "source_type": "wikipedia",
                    }
                )
        except Exception:
            continue

    return results


def collect_sources(topic: str, seed_urls: list[str]) -> list[dict[str, Any]]:
    """Collect readable text from seed URLs plus 1-2 Wikipedia background summaries."""
    collected: list[dict[str, Any]] = []
    for url in seed_urls:
        if url.startswith(("http://", "https://")):
            collected.append(fetch_url_text(url))
    collected.extend(fetch_wikipedia_summaries(topic, limit=2))
    return collected


def extract_evidence_with_gemini(
    topic: str,
    angle: str,
    fetched_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Extract structured facts, numbers, mechanisms, and counter-arguments bound to source_url."""
    usable = [s for s in fetched_sources if s.get("text")]
    sources_blob = "\n\n".join(
        f"SOURCE_URL: {s['url']}\nTITLE: {s['title']}\nEXCERPT:\n{s['text'][:3500]}"
        for s in usable
    ) or "(No live source text retrieved; mark open hypotheses explicitly.)"

    prompt = f"""You are a rigorous research analyst for Margin Notes, an India-focused publication that analyzes Indian society, economics, politics, and public events by tracing their philosophical, psychological, and sociological origins, drawing a parallel example from elsewhere in the world/history, and proposing grounded improvements.
Topic: {topic}
Editorial Angle: {angle}

Below are primary source excerpts. Extract ONLY factual claims supported by these excerpts.
Every fact in `key_facts` MUST include the exact source_url from the excerpts below. Do NOT invent URLs, statistics, or dates.

{sources_blob}

Return ONLY valid JSON with this exact schema:
{{
  "topic": "{topic}",
  "angle": "{angle}",
  "thesis_candidates": ["falsifiable thesis connecting the Indian event to deeper human/institutional origins"],
  "key_facts": [
    {{
      "claim": "atomic factual statement",
      "metric_or_date": "number/percentage/date if present else empty string",
      "quote": "short verbatim phrase <= 20 words",
      "source_url": "exact URL from excerpts",
      "confidence": "verified_fact | reported_estimate | open_hypothesis"
    }}
  ],
  "mechanisms": ["underlying economic/institutional/political incentive mechanism"],
  "deep_origins": {{
    "philosophical": ["philosophical root or ethical tension (e.g. social contract, liberty vs order, dharma/duty vs rights)"],
    "psychological": ["psychological driver (e.g. status anxiety, loss aversion, ingroup bias, revealed preferences)"],
    "sociological": ["sociological structure (e.g. social norms, trust/social capital, collective action, institutional path dependence)"]
  }},
  "parallel_examples": [
    {{
      "context": "Specific country, society, or historical case outside India facing the same underlying pattern (qualitative unless verified in excerpts; do NOT invent numbers)",
      "similarity": "How the underlying human/institutional mechanism rhymes with India",
      "difference": "Key contextual difference in India",
      "wikipedia_query": "Short 2-5 word Wikipedia search term to fetch verified background on this parallel (e.g. 'Singapore public housing HDB')",
      "source_url": ""
    }}
  ],
  "improvement_suggestions": ["concrete, mechanism-aware suggestion for improvement with honest trade-offs"],
  "counter_arguments": ["strongest steelman counter-argument"],
  "chart_data_ideas": [
    {{
      "title": "short chart title",
      "x_label": "label",
      "y_label": "label",
      "labels": ["A", "B", "C"],
      "values": [10, 20, 30],
      "source_url": "exact URL"
    }}
  ]
}}
"""
    res = generate_text(prompt, json_mode=True)
    brief = res.as_json()

    # Fetch 1 verified Wikipedia summary for the top parallel example so writers have a citable source
    parallel_sources: list[dict[str, Any]] = []
    parallels = brief.get("parallel_examples")
    if isinstance(parallels, list):
        for p in parallels[:1]:
            if isinstance(p, dict) and p.get("wikipedia_query"):
                wiki_hits = fetch_wikipedia_summaries(str(p["wikipedia_query"]), limit=1)
                if wiki_hits:
                    hit = wiki_hits[0]
                    p["source_url"] = hit["url"]
                    parallel_sources.append(hit)

    brief["parallel_sources"] = parallel_sources
    all_raw = list(fetched_sources) + parallel_sources
    brief["raw_sources"] = [
        {"url": s["url"], "title": s["title"], "status": s["status"], "source_type": s["source_type"]}
        for s in all_raw
    ]
    return brief


def run_research(
    job_id: str,
    jobs_root: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Run grounded source collection + Gemini fact extraction for a job."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    topic = str(job_data.get("topic", ""))
    angle = str(job_data.get("angle", ""))
    seed_urls = list(job_data.get("sources", []))

    payload = {"topic": topic, "angle": angle, "sources": seed_urls}
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    sources_path = job_dir / "sources.json"
    brief_path = job_dir / "brief.json"

    if not force and sources_path.exists() and not jobs.should_run_stage(job_id, "research", payload, jobs_root=jobs_root):
        return json.loads(sources_path.read_text(encoding="utf-8"))

    try:
        fetched = collect_sources(topic, seed_urls)
        brief = extract_evidence_with_gemini(topic, angle, fetched)
        serialized = json.dumps(brief, indent=2, ensure_ascii=False) + "\n"
        sources_path.write_text(serialized, encoding="utf-8")
        brief_path.write_text(serialized, encoding="utf-8")
        jobs.mark_stage_done(
            job_id,
            "research",
            payload,
            artifacts=["sources.json", "brief.json"],
            jobs_root=jobs_root,
        )
        return brief
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "research", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
