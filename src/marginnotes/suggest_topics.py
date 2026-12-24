"""RSS topic ingestion and Gemini theory-lens topic suggester (Steps 1.18-1.19)."""

from __future__ import annotations

import re
from typing import Any

import feedparser
import requests

from marginnotes.config import REPO_ROOT, load_config
from marginnotes.llm import generate_text
from marginnotes.sheets import ControlPanelClient

DEFAULT_TIMEOUT = 10
USER_AGENT = "MarginNotesBot/0.1 (+https://github.com/Prasiddhanarayan/margin-notes)"


def fetch_rss_items(
    feeds: list[dict[str, str]] | None = None,
    max_per_feed: int = 8,
    timeout: int = DEFAULT_TIMEOUT,
) -> list[dict[str, str]]:
    """Fetch recent headlines, summaries, and URLs from configured RSS feeds."""
    cfg = load_config()
    feed_list = feeds if feeds is not None else cfg.get("feeds", [])

    items: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()

    for feed_info in feed_list:
        url = feed_info.get("url", "").strip()
        source_name = feed_info.get("name", url)
        if not url:
            continue
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception:
            continue

        count = 0
        for entry in parsed.entries:
            link = str(entry.get("link", "")).strip()
            title = str(entry.get("title", "")).strip()
            if not link or not title:
                continue
            norm_title = re.sub(r"\W+", " ", title.lower()).strip()
            if link in seen_urls or norm_title in seen_titles:
                continue
            seen_urls.add(link)
            seen_titles.add(norm_title)

            raw_summary = str(entry.get("summary", entry.get("description", "")))
            clean_summary = re.sub(r"<[^>]+>", " ", raw_summary)
            clean_summary = re.sub(r"\s+", " ", clean_summary).strip()[:400]

            items.append(
                {
                    "source": source_name,
                    "title": title,
                    "url": link,
                    "summary": clean_summary,
                }
            )
            count += 1
            if count >= max_per_feed:
                break

    return items


def next_topic_id(existing_topics: list[dict[str, Any]], prefix: str = "MN") -> str:
    """Compute the next sequential topic ID such as MN-001."""
    max_num = 0
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$", re.IGNORECASE)
    for rec in existing_topics:
        match = pattern.match(str(rec.get("ID", "")).strip())
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{prefix}-{max_num + 1:03d}"


def propose_topics_with_gemini(
    rss_items: list[dict[str, str]],
    existing_titles: list[str] | None = None,
    count: int = 5,
) -> list[dict[str, Any]]:
    """Ask Gemini to turn raw RSS items into sharp theory-lens Margin Notes topics."""
    style_path = REPO_ROOT / "docs" / "STYLE_GUIDE.md"
    style_guide = style_path.read_text(encoding="utf-8") if style_path.exists() else ""

    headlines_blob = "\n".join(
        f"- [{item['source']}] {item['title']} | {item['url']} | {item['summary']}"
        for item in rss_items[:45]
    )
    existing_blob = "\n".join(f"- {t}" for t in (existing_titles or [])) or "(none)"

    prompt = f"""You are the editorial strategist for Margin Notes (English newsletter + 60-90s English YouTube Shorts focused on India).
Follow this Style Guide strictly:
{style_guide}

Existing topics already covered (do NOT duplicate):
{existing_blob}

Recent RSS items:
{headlines_blob}

Pick exactly {count} non-duplicate, high-signal topic ideas rooted in **India** (Indian society, economics, politics, governance, institutions, urban life, or public culture).
Skip non-India stories unless they have a major direct impact on India.
Each idea must support our 5-part Margin Notes arc:
1. A concrete Indian event, policy, economic shift, or societal trend from the RSS items above.
2. Deep philosophical, psychological, and sociological origins explaining *why* it happens.
3. A compelling parallel example from another country or historical era.
4. Constructive, mechanism-aware suggestions for improvement.

Return ONLY a JSON array of {count} objects with exact keys:
- "topic": concise India-relevant headline (<= 14 words)
- "angle": 2-sentence editorial pitch naming (a) the analytical thesis & philosophical/psychological/sociological root, (b) a promising global/historical parallel, and (c) the direction for improvement
- "sources": array of 1-3 exact source URLs from the RSS items above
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
    count: int = 5,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Fetch RSS feeds, generate 5 theory-lens topics, and append to Topics tab."""
    rss_items = fetch_rss_items()
    if not rss_items:
        raise RuntimeError("No RSS items could be fetched. Check internet connectivity or feeds in config.yaml.")

    sheet_client = client or (None if dry_run else ControlPanelClient())
    existing = sheet_client.get_topics() if sheet_client else []
    existing_titles = [str(r.get("Topic", "")) for r in existing if r.get("Topic")]

    proposals = propose_topics_with_gemini(rss_items, existing_titles=existing_titles, count=count)
    added: list[dict[str, Any]] = []
    running = list(existing)

    for prop in proposals:
        job_id = next_topic_id(running)
        sources_val = prop.get("sources", [])
        raw_urls = sources_val if isinstance(sources_val, list) else str(sources_val).splitlines()
        clean_urls: list[str] = []
        for u in raw_urls:
            token = str(u).strip().split()[0] if str(u).strip() else ""
            if token.startswith(("http://", "https://")):
                clean_urls.append(token)
        sources_str = "\n".join(clean_urls)

        record = {
            "ID": job_id,
            "Topic": str(prop.get("topic", "")).strip(),
            "Angle": str(prop.get("angle", "")).strip(),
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
