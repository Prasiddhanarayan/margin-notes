"""Interactive Gate 2 HTML preview generator for newsletter + Short scenes (Step 1.44)."""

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
        attr = f"<small>{html.escape(info.get('attribution', ''))}</small>" if info.get("attribution") else ""
        figure = (
            f"\n<figure class='nl-figure'>"
            f"<img src='{html.escape(info['path'])}' alt='{html.escape(info.get('caption', ''))}'/>"
            f"<figcaption>{html.escape(info.get('caption', ''))} {attr}</figcaption>"
            f"</figure>\n"
        )
        if marker in article_md:
            article_md = article_md.replace(marker, figure)

    article_html = markdown.markdown(article_md, extensions=["tables", "fenced_code"])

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

    video_block = (
        "<video controls width='320' style='border-radius:16px;box-shadow:0 8px 30px rgba(0,0,0,.25)' src='short.mp4'></video>"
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
<title>Margin Notes Gate 2 Preview — {html.escape(job_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Inter', sans-serif; background:#FAF8F5; color:#16161A; margin:0; padding:32px; }}
  .wrap {{ max-width:1180px; margin:0 auto; }}
  header {{ background:#1A1A2E; color:#FAF8F5; padding:24px 28px; border-radius:16px; margin-bottom:28px; }}
  .grid {{ display:grid; grid-template-columns: 1.5fr 1fr; gap:28px; align-items:start; }}
  .panel {{ background:#fff; border-radius:14px; padding:24px; box-shadow:0 4px 20px rgba(0,0,0,.06); margin-bottom:24px; }}
  .scenes {{ display:grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap:16px; }}
  .scene-card {{ background:#F8F9FB; border:1px solid #E5E7EB; border-radius:12px; padding:12px; }}
  .scene-media {{ width:100%; border-radius:8px; aspect-ratio:9/16; object-fit:cover; background:#1A1A2E; }}
  .nl-figure img {{ max-width:100%; border-radius:10px; }}
  .badge {{ font-size:12px; font-weight:700; color:#E94560; text-transform:uppercase; margin-bottom:8px; }}
  .muted {{ color:#6B7280; }}
  pre {{ background:#111827; color:#E5E7EB; padding:14px; border-radius:10px; overflow:auto; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="badge">Margin Notes · Gate 2 Review</div>
    <h1 style="margin:6px 0 4px">{html.escape(job_id)} — {html.escape(str(job_data.get('topic', '')))}</h1>
    <div>Status: <strong>{html.escape(str(job_data.get('status', '')))}</strong> · Synthetic Media Flag: <strong>{rights_data.get('realistic_ai', False)}</strong></div>
  </header>
  <div class="grid">
    <section class="panel">
      <h2>English Newsletter Preview</h2>
      {article_html}
    </section>
    <aside>
      <div class="panel">
        <h2>Rendered YouTube Short</h2>
        {video_block}
      </div>
      <div class="panel">
        <h2>QA Report</h2>
        {qa_html}
      </div>
      <div class="panel">
        <h2>Rights & AI Disclosure Log</h2>
        <pre>{html.escape(json.dumps(rights_data, indent=2))}</pre>
      </div>
    </aside>
  </div>
  <section class="panel">
    <h2>Short Storyboard Contact Sheet ({len(scene_cards)} Scenes)</h2>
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
