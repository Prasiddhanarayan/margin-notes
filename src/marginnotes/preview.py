"""Interactive Gate 2 HTML preview generator for newsletter + Short scenes (Step 1.44).

Styled as a smooth, magazine-grade reading experience (warm paper palette, refined serif
body typography, crisp sans headings, generous paragraph spacing, pull-quotes, and cleanly
framed inline visuals).
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import markdown

from marginnotes import jobs


def build_preview_html(job_id: str, *, jobs_root: Path | None = None) -> Path:
    """Compile jobs/<id>/preview.html combining newsletter, Short storyboard, video, and rights log."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)

    article_md = (job_dir / "article.md").read_text(encoding="utf-8") if (job_dir / "article.md").exists() else "*No article.md yet.*"
    visuals_manifest = (
        json.loads((job_dir / "visuals_manifest.json").read_text(encoding="utf-8"))
        if (job_dir / "visuals_manifest.json").exists()
        else {"scenes": {}, "newsletter": {}}
    )

    # Inject rendered newsletter visual slots into markdown before HTML conversion
    for slot_id, info in visuals_manifest.get("newsletter", {}).items():
        marker = f"<!-- VISUAL:{slot_id} -->"
        attr = f"<span class='fig-attr'>{html.escape(info.get('attribution', ''))}</span>" if info.get("attribution") else ""
        figure = (
            f"\n<figure class='nl-figure'>"
            f"<img src='{html.escape(info['path'])}' alt='{html.escape(info.get('caption', ''))}'/>"
            f"<figcaption>{html.escape(info.get('caption', ''))}{attr}</figcaption>"
            f"</figure>\n"
        )
        if marker in article_md:
            article_md = article_md.replace(marker, figure)

    article_html = markdown.markdown(article_md, extensions=["tables", "fenced_code", "sane_lists"])

    short_data = (
        json.loads((job_dir / "short.json").read_text(encoding="utf-8"))
        if (job_dir / "short.json").exists()
        else {"scenes": [], "title": job_data.get("topic", "")}
    )
    rights_data = (
        json.loads((job_dir / "rights_log.json").read_text(encoding="utf-8"))
        if (job_dir / "rights_log.json").exists()
        else {"realistic_ai": False, "assets": []}
    )
    qa_data = (
        json.loads((job_dir / "qa_report.json").read_text(encoding="utf-8"))
        if (job_dir / "qa_report.json").exists()
        else None
    )

    hero_block = (
        "<div class='hero-wrap'><img src='hero.png' alt='Issue Hero'/></div>"
        if (job_dir / "hero.png").exists()
        else ""
    )

    video_block = (
        "<video controls class='short-player' src='short.mp4'></video>"
        if (job_dir / "short.mp4").exists()
        else "<div class='muted'>short.mp4 not rendered yet.</div>"
    )

    scene_cards = []
    for sc in short_data.get("scenes", []):
        sid = str(sc["scene_id"])
        asset = visuals_manifest.get("scenes", {}).get(sid, "")
        media_tag = (
            f"<video controls muted loop src='{html.escape(asset)}' class='scene-media'></video>"
            if asset.endswith(".mp4")
            else (f"<img src='{html.escape(asset)}' class='scene-media'/>" if asset else "")
        )
        scene_cards.append(
            f"<div class='scene-card'>"
            f"<div class='badge'>Scene {sid} · {html.escape(sc.get('visual_type', ''))}</div>"
            f"{media_tag}"
            f"<h4>{html.escape(sc.get('on_screen_text', ''))}</h4>"
            f"<p>{html.escape(sc.get('narration', ''))}</p>"
            f"</div>"
        )

    qa_html = (
        f"<pre>{html.escape(json.dumps(qa_data, indent=2))}</pre>" if qa_data else "<p class='muted'>QA not run yet.</p>"
    )

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Margin Notes — {html.escape(job_id)}</title>
<style>
  :root {{
    --paper: #F7F5F0;
    --surface: #FFFFFF;
    --ink: #2B2B30;
    --ink-strong: #17171B;
    --muted: #64646E;
    --accent: #C84B31;
    --accent-soft: #FBF4F1;
    --border: #E8E4DC;
    --header-bg: #1E202B;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif;
    background: var(--paper);
    color: var(--ink);
    margin: 0;
    padding: 36px 24px 64px;
    -webkit-font-smoothing: antialiased;
  }}
  .wrap {{ max-width: 1220px; margin: 0 auto; }}
  header {{
    background: var(--header-bg);
    color: #F7F5F0;
    padding: 28px 32px;
    border-radius: 16px;
    margin-bottom: 32px;
    border-bottom: 3px solid var(--accent);
  }}
  header h1 {{
    margin: 8px 0 8px;
    font-family: Georgia, 'Iowan Old Style', 'Charter', serif;
    font-size: 1.75rem;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: #FFFFFF;
  }}
  .meta-line {{ color: #C5C8D4; font-size: 0.92rem; }}
  .grid {{ display: grid; grid-template-columns: 1.65fr 1fr; gap: 32px; align-items: start; }}
  @media (max-width: 960px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  .panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 32px 36px;
    box-shadow: 0 4px 24px rgba(24, 24, 30, 0.04);
    margin-bottom: 24px;
  }}
  .sidebar-panel {{ padding: 24px 26px; }}
  .section-kicker {{
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--accent);
    margin-bottom: 14px;
  }}
  /* Magazine-grade newsletter typography */
  .article-body {{
    font-family: Georgia, 'Iowan Old Style', 'Charter', 'Times New Roman', serif;
    font-size: 18px;
    line-height: 1.82;
    color: var(--ink);
    max-width: 68ch;
  }}
  .article-body h1 {{
    font-family: Georgia, 'Iowan Old Style', serif;
    font-size: 2.05rem;
    line-height: 1.24;
    color: var(--ink-strong);
    margin: 0 0 14px;
    letter-spacing: -0.015em;
  }}
  .article-body h2 {{
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', sans-serif;
    font-size: 1.28rem;
    font-weight: 700;
    line-height: 1.35;
    color: var(--ink-strong);
    margin: 2.2em 0 0.75em;
    padding-top: 0.9em;
    border-top: 1px solid var(--border);
    letter-spacing: -0.01em;
  }}
  .article-body p {{
    margin: 0 0 1.3em;
  }}
  .article-body strong {{
    color: var(--ink-strong);
    font-weight: 700;
  }}
  .article-body em {{
    color: #42424C;
    font-style: italic;
  }}
  .article-body a {{
    color: var(--accent);
    text-decoration: underline;
    text-decoration-color: rgba(200, 75, 49, 0.35);
    text-underline-offset: 3px;
  }}
  .article-body a:hover {{
    text-decoration-color: var(--accent);
  }}
  .article-body blockquote {{
    margin: 1.8em 0;
    padding: 18px 24px;
    background: var(--accent-soft);
    border-left: 4px solid var(--accent);
    border-radius: 0 12px 12px 0;
    font-style: italic;
    font-size: 1.08rem;
    line-height: 1.68;
    color: var(--ink-strong);
  }}
  .article-body blockquote p {{ margin: 0; }}
  .article-body ul, .article-body ol {{
    margin: 0.6em 0 1.4em;
    padding-left: 1.4em;
  }}
  .article-body li {{
    margin-bottom: 0.75em;
  }}
  .nl-figure {{
    margin: 2em 0;
    padding: 14px;
    background: var(--paper);
    border: 1px solid var(--border);
    border-radius: 14px;
  }}
  .nl-figure img {{
    display: block;
    width: 100%;
    height: auto;
    border-radius: 10px;
  }}
  .nl-figure figcaption {{
    margin-top: 12px;
    font-family: -apple-system, BlinkMacSystemFont, 'Inter', sans-serif;
    font-size: 0.86rem;
    line-height: 1.5;
    color: var(--muted);
  }}
  .fig-attr {{
    display: block;
    margin-top: 4px;
    font-size: 0.78rem;
    color: #82828E;
  }}
  .hero-wrap {{ margin-bottom: 24px; }}
  .hero-wrap img {{ width: 100%; border-radius: 12px; border: 1px solid var(--border); }}
  .short-player {{
    width: 100%;
    max-width: 320px;
    display: block;
    margin: 0 auto;
    border-radius: 16px;
    box-shadow: 0 10px 30px rgba(24, 24, 30, 0.18);
  }}
  .scenes {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 18px; }}
  .scene-card {{
    background: var(--paper);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 14px;
  }}
  .scene-card h4 {{
    margin: 10px 0 6px;
    font-size: 0.96rem;
    color: var(--ink-strong);
  }}
  .scene-card p {{
    margin: 0;
    font-size: 0.85rem;
    line-height: 1.55;
    color: var(--muted);
  }}
  .scene-media {{
    width: 100%;
    border-radius: 10px;
    aspect-ratio: 9 / 16;
    object-fit: cover;
    background: #1E202B;
  }}
  .badge {{
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    color: var(--accent);
    text-transform: uppercase;
    margin-bottom: 8px;
  }}
  .muted {{ color: var(--muted); }}
  pre {{
    background: #1B1D26;
    color: #DFE3EE;
    padding: 14px;
    border-radius: 10px;
    overflow: auto;
    font-size: 12px;
    line-height: 1.5;
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="badge" style="color:#F29F8F">Margin Notes · Gate 2 Editorial Review</div>
    <h1>{html.escape(job_id)} — {html.escape(str(job_data.get('topic', '')))}</h1>
    <div class="meta-line">Status: <strong>{html.escape(str(job_data.get('status', '')))}</strong> · Synthetic Media Flag: <strong>{rights_data.get('realistic_ai', False)}</strong></div>
  </header>
  <div class="grid">
    <section class="panel">
      <div class="section-kicker">English Newsletter Issue</div>
      {hero_block}
      <article class="article-body">
        {article_html}
      </article>
    </section>
    <aside>
      <div class="panel sidebar-panel">
        <div class="section-kicker">Rendered YouTube Short (9:16)</div>
        {video_block}
      </div>
      <div class="panel sidebar-panel">
        <div class="section-kicker">Automated QA Report</div>
        {qa_html}
      </div>
      <div class="panel sidebar-panel">
        <div class="section-kicker">Rights &amp; AI Disclosure Log</div>
        <pre>{html.escape(json.dumps(rights_data, indent=2))}</pre>
      </div>
    </aside>
  </div>
  <section class="panel">
    <div class="section-kicker">Short Storyboard Contact Sheet ({len(scene_cards)} Scenes)</div>
    <div class="scenes">{''.join(scene_cards)}</div>
  </section>
</div>
</body>
</html>
"""
    preview_path = job_dir / "preview.html"
    preview_path.write_text(page, encoding="utf-8")
    jobs.mark_stage_done(job_id, "preview", {"status": job_data.get("status")}, artifacts=["preview.html"], jobs_root=jobs_root)
    return preview_path
