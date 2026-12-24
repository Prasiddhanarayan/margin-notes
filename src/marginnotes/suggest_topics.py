"""RSS topic ingestion and Gemini India-focused multi-domain topic suggester (Steps 1.18-1.19)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
from typing import Any

import feedparser
import requests

from marginnotes.config import REPO_ROOT, load_config
from marginnotes.llm import generate_text
from marginnotes.sheets import ControlPanelClient
from marginnotes.topic_memory import (
    build_preference_prompt_block,
    get_all_known_titles,
    get_highest_topic_num,
    load_topic_history,
    sync_and_prune_sheet,
)

DEFAULT_TIMEOUT = 8
USER_AGENT = "MarginNotesBot/0.1 (+https://github.com/Prasiddhanarayan/margin-notes)"


def _fetch_single_feed(
    feed_info: dict[str, str],
    max_per_feed: int,
    timeout: int,
) -> list[dict[str, str]]:
    url = feed_info.get("url", "").strip()
    source_name = feed_info.get("name", url)
    if not url:
        return []
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception:
        return []

    rows: list[dict[str, str]] = []
    for entry in parsed.entries:
        link = str(entry.get("link", "")).strip()
        title = str(entry.get("title", "")).strip()
        if not link or not title:
            continue
        raw_summary = str(entry.get("summary", entry.get("description", "")))
        clean_summary = re.sub(r"<[^>]+>", " ", raw_summary)
        clean_summary = re.sub(r"\s+", " ", clean_summary).strip()[:300]
        rows.append(
            {
                "source": source_name,
                "title": title,
                "url": link,
                "summary": clean_summary,
            }
        )
        if len(rows) >= max_per_feed:
            break
    return rows


def fetch_rss_items(
    feeds: list[dict[str, str]] | None = None,
    max_per_feed: int | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> list[dict[str, str]]:
    """Fetch recent headlines concurrently across all feeds and round-robin interleave for breadth."""
    cfg = load_config()
    feed_list = feeds if feeds is not None else cfg.get("feeds", [])
    per_feed = max_per_feed if max_per_feed is not None else int(cfg.get("topics", {}).get("max_per_feed", 6))

    if not feed_list:
        return []

    with ThreadPoolExecutor(max_workers=min(8, len(feed_list))) as pool:
        buckets = list(pool.map(lambda fi: _fetch_single_feed(fi, per_feed, timeout), feed_list))

    # Round-robin interleave across feeds so every beat (law, cities, education, culture, startups, etc.)
    # appears near the top rather than being crowded out by the first few feeds.
    items: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    max_len = max((len(b) for b in buckets), default=0)

    for idx in range(max_len):
        for bucket in buckets:
            if idx >= len(bucket):
                continue
            item = bucket[idx]
            norm_title = re.sub(r"\W+", " ", item["title"].lower()).strip()
            if item["url"] in seen_urls or norm_title in seen_titles:
                continue
            seen_urls.add(item["url"])
            seen_titles.add(norm_title)
            items.append(item)

    return items


def next_topic_id(
    existing_topics: list[dict[str, Any]],
    prefix: str = "MN",
    min_num: int = 0,
) -> str:
    """Compute the next sequential topic ID such as MN-001 (never reusing archived IDs)."""
    max_num = max(0, int(min_num))
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$", re.IGNORECASE)
    for rec in existing_topics:
        match = pattern.match(str(rec.get("ID", "")).strip())
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{prefix}-{max_num + 1:03d}"


def propose_topics_with_gemini(
    rss_items: list[dict[str, str]],
    existing_titles: list[str] | None = None,
    count: int = 12,
    focus: str = "",
    preference_block: str = "",
) -> list[dict[str, Any]]:
    """Ask Gemini to turn raw RSS items into a broad, diverse menu of India-focused Margin Notes topics."""
    style_path = REPO_ROOT / "docs" / "STYLE_GUIDE.md"
    style_guide = style_path.read_text(encoding="utf-8") if style_path.exists() else ""

    headlines_blob = "\n".join(
        f"- [{item['source']}] {item['title']} | {item['url']} | {item['summary']}"
        for item in rss_items[:110]
    )
    existing_blob = "\n".join(f"- {t}" for t in (existing_titles or [])) or "(none)"

    focus_instruction = (
        f"SPECIAL FOCUS REQUESTED BY AUTHOR: Prioritize topics related to '{focus.strip()}' within India while keeping distinct angles."
        if focus.strip()
        else (
            "BROAD DOMAIN DIVERSITY REQUIREMENT: Spread the suggestions across as many DISTINCT Indian domains as possible "
            "(e.g., Society & Culture, Economics & Household Finance, Politics & Governance, Education & Youth, "
            "Urban Life & Infrastructure, Startups & Work/Tech, Law & Institutions, Environment & Climate, "
            "Cinema/Media & Public Psychology, Sports & Society). Do NOT cluster multiple picks on the same narrow news event."
        )
    )

    preference_section = f"\n{preference_block.strip()}\n" if preference_block.strip() else ""

    prompt = f"""You are the editorial strategist for Margin Notes (English newsletter + 60-90s English YouTube Shorts focused on India).
Follow this Style Guide strictly:
{style_guide}

Existing or previously discarded topics (do NOT duplicate or re-suggest):
{existing_blob}
{preference_section}
Recent RSS items (interleaved across 20+ Indian feeds spanning politics, economy, society, cities, education, startups, law, environment, culture, and sports):
{headlines_blob}

Pick exactly {count} non-duplicate, high-signal topic ideas rooted in **India** (Indian society, economics, politics, governance, institutions, cities, education, culture, startups, law, environment, cinema, or sports).
Skip non-India stories unless they have a major direct impact on India.
{focus_instruction}

Each idea must support our 5-part Margin Notes arc:
1. A concrete Indian event, policy, economic shift, or societal phenomenon from the RSS items above.
2. Deep philosophical, psychological, and sociological origins explaining *why* it happens.
3. A compelling parallel example from another country, society, or historical era.
4. Constructive, mechanism-aware suggestions for improvement.

Return ONLY a JSON array of {count} objects with exact keys:
- "category": short 1-3 word domain label (e.g. "Society & Culture", "Education & Youth", "Urban India", "Economics", "Politics & Law", "Environment", "Tech & Work", "Sports & Society", "Cinema & Media")
- "topic": concise India-relevant headline (<= 14 words)
- "angle": 2-sentence editorial pitch naming (a) the analytical thesis & philosophical/psychological/sociological root, (b) a promising global/historical parallel, and (c) the direction for improvement
- "sources": array of 1-3 exact source URLs copied verbatim from the RSS items above (no trailing words)
"""
    result = generate_text(prompt, json_mode=True)
    data = result.as_json()
    if isinstance(data, dict) and "topics" in data:
        data = data["topics"]
    if not isinstance(data, list):
        raise ValueError("Expected JSON list of topic suggestions from Gemini.")
    return data[:count]


def suggest_and_push(
    client: ControlPanelClient | None = None,
    count: int | None = None,
    focus: str = "",
    dry_run: bool = False,
    prune_previous_suggestions: bool = True,
    history_path: Any = None,
) -> list[dict[str, Any]]:
    """Archive & remove previous unpicked suggestions, learn from topic history, and push fresh topics."""
    cfg = load_config()
    target_count = count if count is not None else int(cfg.get("topics", {}).get("default_count", 12))

    rss_items = fetch_rss_items()
    if not rss_items:
        raise RuntimeError("No RSS items could be fetched. Check internet connectivity or feeds in config.yaml.")

    sheet_client = client or (None if dry_run else ControlPanelClient())

    # 1. Archive & remove prior unpicked/discarded suggestions so only approved topics stay in the Sheet
    if sheet_client and not dry_run and prune_previous_suggestions:
        sync_and_prune_sheet(sheet_client, history_path=history_path)

    existing = sheet_client.get_topics() if sheet_client else []
    history = load_topic_history(history_path)

    # Combine current Sheet titles with all archived approved + discarded titles
    known_titles = list(dict.fromkeys(
        [str(r.get("Topic", "")).strip() for r in existing if r.get("Topic")]
        + get_all_known_titles(history)
    ))
    preference_block = build_preference_prompt_block(history)
    min_id_num = get_highest_topic_num(history, existing)

    proposals = propose_topics_with_gemini(
        rss_items,
        existing_titles=known_titles,
        count=target_count,
        focus=focus,
        preference_block=preference_block,
    )
    added: list[dict[str, Any]] = []
    running = list(existing)

    for prop in proposals:
        job_id = next_topic_id(running, min_num=min_id_num)
        sources_val = prop.get("sources", [])
        raw_urls = sources_val if isinstance(sources_val, list) else str(sources_val).splitlines()
        clean_urls: list[str] = []
        for u in raw_urls:
            token = str(u).strip().split()[0] if str(u).strip() else ""
            if token.startswith(("http://", "https://")):
                clean_urls.append(token)
        sources_str = "\n".join(clean_urls)

        category = str(prop.get("category", "")).strip()
        raw_angle = str(prop.get("angle", "")).strip()
        angle_str = f"[{category}] {raw_angle}" if category and not raw_angle.startswith("[") else raw_angle

        record = {
            "ID": job_id,
            "Topic": str(prop.get("topic", "")).strip(),
            "Angle": angle_str,
            "Sources": sources_str,
            "Status": "Suggested",
        }
        running.append(record)
        added.append(record)

        if sheet_client and not dry_run:
            sheet_client.add_topic(
                job_id=record["ID"],
                topic=record["Topic"],
                angle=record["Angle"],
                sources=record["Sources"],
                status="Suggested",
            )

    return added


def main() -> None:
    added = suggest_and_push()
    print(f"Suggested {len(added)} topics:")
    for item in added:
        print(f"  {item['ID']}: {item['Topic']}")


if __name__ == "__main__":
    main()
