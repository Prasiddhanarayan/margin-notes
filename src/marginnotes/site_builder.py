"""Static newsletter site compiler, RSS feed generator, and GitHub Pages publisher (Steps 1.55-1.56)."""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import markdown
from jinja2 import Environment, FileSystemLoader, select_autoescape

from marginnotes import jobs
from marginnotes.config import REPO_ROOT, get_env


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:64] or "issue"


def _jinja_env(templates_dir: Path | None = None) -> Environment:
    tdir = templates_dir or (REPO_ROOT / "site_templates")
    return Environment(
        loader=FileSystemLoader(str(tdir)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def _render_rss(issues: list[dict[str, Any]], base_url: str) -> str:
    clean_base = base_url.rstrip("/")
    now_rfc = format_datetime(datetime.now(timezone.utc))
    items_xml = []
    for issue in issues:
        link = f"{clean_base}/issues/{issue['slug']}/index.html"
        pub_dt = datetime.fromisoformat(issue["published_at"])
        desc = html.escape(issue.get("subtitle") or issue.get("thesis") or issue["title"])
        items_xml.append(
            f"""    <item>
      <title>{html.escape(issue['title'])}</title>
      <link>{html.escape(link)}</link>
      <guid>{html.escape(link)}</guid>
      <pubDate>{format_datetime(pub_dt)}</pubDate>
      <description>{desc}</description>
    </item>"""
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Margin Notes</title>
    <link>{html.escape(clean_base)}/</link>
    <description>Independent essays and 60–90s YouTube Shorts through a theory lens.</description>
    <language>en-us</language>
    <lastBuildDate>{now_rfc}</lastBuildDate>
{chr(10).join(items_xml)}
  </channel>
</rss>
"""


def build_site_for_job(
    job_id: str,
    *,
    youtube_url: str = "",
    jobs_root: Path | None = None,
    site_dir: Path | None = None,
    templates_dir: Path | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Compile a job's article.md + embedded visuals into site/issues/<slug>/, index.html, and feed.xml."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    article_path = job_dir / "article.md"
    if not article_path.exists():
        raise FileNotFoundError(f"Missing {article_path}. Run draft_newsletter first.")

    out_site = site_dir or (REPO_ROOT / "site")
    tdir = templates_dir or (REPO_ROOT / "site_templates")
    out_site.mkdir(parents=True, exist_ok=True)
    if (tdir / "style.css").exists():
        shutil.copy2(tdir / "style.css", out_site / "style.css")

    meta = (
        json.loads((job_dir / "newsletter_meta.json").read_text(encoding="utf-8"))
        if (job_dir / "newsletter_meta.json").exists()
        else {}
    )
    title = meta.get("title") or job_data.get("topic") or job_id
    subtitle = meta.get("subtitle") or job_data.get("angle") or ""
    thesis = meta.get("thesis") or subtitle
    slug = f"{job_id.lower()}-{slugify(title)}"

    issue_dir = out_site / "issues" / slug
    assets_dir = issue_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    # Copy hero card if present
    hero_rel = ""
    if (job_dir / "hero.png").exists():
        shutil.copy2(job_dir / "hero.png", assets_dir / "hero.png")
        hero_rel = "assets/hero.png"

    # Inject newsletter visual slots & copy images
    raw_md = article_path.read_text(encoding="utf-8")
    # Remove duplicate top H1 if template already renders title
    body_md = re.sub(r"^#\s+.+\n+", "", raw_md, count=1)

    vis_manifest = (
        json.loads((job_dir / "visuals_manifest.json").read_text(encoding="utf-8"))
        if (job_dir / "visuals_manifest.json").exists()
        else {"newsletter": {}}
    )
    for slot_id, info in vis_manifest.get("newsletter", {}).items():
        src_img = job_dir / info["path"]
        if not src_img.exists():
            continue
        dst_name = src_img.name
        shutil.copy2(src_img, assets_dir / dst_name)
        attr = f"<br/><small>{html.escape(info['attribution'])}</small>" if info.get("attribution") else ""
        fig_html = (
            f"\n<figure class='nl-figure'>"
            f"<img src='assets/{html.escape(dst_name)}' alt='{html.escape(info.get('caption', ''))}' />"
            f"<figcaption>{html.escape(info.get('caption', ''))}{attr}</figcaption>"
            f"</figure>\n"
        )
        marker = f"<!-- VISUAL:{slot_id} -->"
        if marker in body_md:
            body_md = body_md.replace(marker, fig_html)
        else:
            body_md += "\n" + fig_html

    body_html = markdown.markdown(body_md, extensions=["tables", "fenced_code"])

    now_dt = datetime.now(timezone.utc)
    issue_record = {
        "job_id": job_id,
        "slug": slug,
        "title": title,
        "subtitle": subtitle,
        "thesis": thesis,
        "youtube_url": youtube_url,
        "hero_image": hero_rel,
        "published_date": now_dt.strftime("%b %d, %Y"),
        "published_at": now_dt.isoformat(),
    }

    # Update persistent issues index JSON
    index_json_path = out_site / "issues.json"
    issues: list[dict[str, Any]] = (
        json.loads(index_json_path.read_text(encoding="utf-8")) if index_json_path.exists() else []
    )
    issues = [i for i in issues if i.get("job_id") != job_id]
    issues.insert(0, issue_record)
    index_json_path.write_text(json.dumps(issues, indent=2) + "\n", encoding="utf-8")

    # Render article HTML, archive index.html, and feed.xml
    env = _jinja_env(tdir)
    article_html = env.get_template("article.html").render(
        issue=issue_record,
        body_html=body_html,
        base_prefix="../../",
    )
    (issue_dir / "index.html").write_text(article_html, encoding="utf-8")

    index_html = env.get_template("index.html").render(
        issues=issues,
        base_prefix="",
    )
    (out_site / "index.html").write_text(index_html, encoding="utf-8")

    resolved_base = (base_url or get_env("SITE_BASE_URL") or "https://prasiddhanarayan.github.io/margin-notes").rstrip("/")
    (out_site / "feed.xml").write_text(_render_rss(issues, resolved_base), encoding="utf-8")

    live_url = f"{resolved_base}/issues/{slug}/index.html"
    return {
        "job_id": job_id,
        "slug": slug,
        "title": title,
        "article_html": article_html,
        "body_html": body_html,
        "local_path": str(issue_dir / "index.html"),
        "live_url": live_url,
    }


def publish_newsletter(
    job_id: str,
    *,
    youtube_url: str = "",
    dry_run: bool = False,
    push: bool = True,
    jobs_root: Path | None = None,
    site_dir: Path | None = None,
) -> dict[str, Any]:
    """Build site/ for job_id and optionally commit & push site/ to trigger GitHub Pages."""
    built = build_site_for_job(job_id, youtube_url=youtube_url, jobs_root=jobs_root, site_dir=site_dir)
    if dry_run or not push:
        built["pushed"] = False
        return built

    repo = REPO_ROOT
    subprocess.run(["git", "-C", str(repo), "add", "site/"], check=True)
    diff = subprocess.run(["git", "-C", str(repo), "diff", "--cached", "--quiet"])
    if diff.returncode != 0:
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", f"Publish newsletter issue {job_id}"],
            check=True,
        )
        subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], check=True)
        built["pushed"] = True
    else:
        built["pushed"] = False
    return built
