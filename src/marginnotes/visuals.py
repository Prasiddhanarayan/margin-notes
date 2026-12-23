"""Visual generator for newsletter & Short scenes (Step 1.41 + Step 1.43).

Produces:
- Gemini native AI images (`gemini-2.5-flash-image`)
- Clean editorial Pillow diagrams/quote cards (always works offline as fallback)
- Attributed royalty-free Wikimedia Commons photos
Logs every asset into jobs/<id>/rights_log.json automatically.
"""

from __future__ import annotations

import base64
import json
import textwrap
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

from marginnotes import jobs
from marginnotes.charts import render_animated_chart, render_static_chart
from marginnotes.config import get_env, load_config
from marginnotes.models import NewsletterDraft, ShortScript
from marginnotes.rights import log_asset_right

USER_AGENT = "MarginNotesVisuals/0.1 (+https://github.com/Prasiddhanarayan/margin-notes)"


def _load_font(size: int) -> ImageFont.ImageFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_editorial_card(
    title: str,
    subtitle: str,
    out_png: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    badge: str = "MARGIN NOTES",
) -> Path:
    """Create a crisp brand-styled Pillow editorial card or diagram visual."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), color=(26, 26, 46))
    draw = ImageDraw.Draw(img)

    # Subtle accent bar & geometric frame
    accent = (233, 69, 96)
    draw.rectangle([72, 120, 220, 134], fill=accent)
    draw.rounded_rectangle([60, 80, width - 60, height - 80], radius=28, outline=(57, 72, 103), width=4)

    badge_font = _load_font(34 if height > width else 28)
    title_font = _load_font(68 if height > width else 52)
    body_font = _load_font(40 if height > width else 30)

    draw.text((72, 160), badge.upper(), fill=accent, font=badge_font)

    wrapped_title = textwrap.fill(title.strip() or "Margin Notes Analysis", width=22 if height > width else 34)
    draw.multiline_text((72, 260), wrapped_title, fill=(250, 248, 245), font=title_font, spacing=18)

    if subtitle.strip():
        wrapped_sub = textwrap.fill(subtitle.strip()[:260], width=34 if height > width else 55)
        y_sub = int(height * 0.56)
        draw.multiline_text((72, y_sub), wrapped_sub, fill=(184, 193, 236), font=body_font, spacing=14)

    draw.text((72, height - 150), "Margin Notes — Theory Lens", fill=(156, 163, 175), font=badge_font)
    img.save(out_png, format="PNG")
    return out_png


def generate_gemini_image(prompt: str, out_png: Path, *, aspect_ratio: str = "9:16") -> bool:
    """Attempt native Gemini image generation; returns True if PNG written."""
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        return False

    cfg = load_config()
    image_model = cfg.get("gemini", {}).get("image_model", "gemini-2.5-flash-image")
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=image_model,
            contents=f"{prompt}. Clean modern editorial illustration, aspect ratio {aspect_ratio}, no text watermark.",
            config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
        )
        for cand in getattr(resp, "candidates", []) or []:
            for part in getattr(getattr(cand, "content", None), "parts", []) or []:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    raw_bytes = inline.data
                    if isinstance(raw_bytes, str):
                        raw_bytes = base64.b64decode(raw_bytes)
                    out_png.parent.mkdir(parents=True, exist_ok=True)
                    out_png.write_bytes(raw_bytes)
                    return True
    except Exception:
        return False
    return False


def fetch_wikimedia_photo(query: str, out_path: Path, timeout: int = 10) -> dict[str, str] | None:
    """Fetch a royalty-free / CC photo from Wikimedia Commons with author & license attribution."""
    try:
        search_url = (
            "https://commons.wikimedia.org/w/api.php"
            f"?action=query&generator=search&gsrsearch={quote(query)}&gsrnamespace=6&gsrlimit=3"
            "&prop=imageinfo&iiprop=url|extmetadata&iiurlwidth=1280&format=json"
        )
        resp = requests.get(search_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            infos = page.get("imageinfo", [])
            if not infos:
                continue
            info = infos[0]
            img_url = info.get("thumburl") or info.get("url", "")
            if not img_url or img_url.lower().endswith((".svg", ".pdf", ".ogg", ".webm")):
                continue
            meta = info.get("extmetadata", {})
            license_name = meta.get("LicenseShortName", {}).get("value", "CC / Public Domain")
            artist = meta.get("Artist", {}).get("value", "Wikimedia Commons contributor")
            img_resp = requests.get(img_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            img_resp.raise_for_status()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(img_resp.content)
            return {
                "source_url": info.get("descriptionurl", img_url),
                "license": license_name,
                "attribution": f"{artist} via Wikimedia Commons ({license_name})",
            }
    except Exception:
        return None
    return None


def build_job_visuals(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    use_live_apis: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """Generate visuals for both Short scenes and Newsletter slots, logging all rights."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    visuals_dir = job_dir / "visuals"
    visuals_dir.mkdir(parents=True, exist_ok=True)

    short_path = job_dir / "short.json"
    meta_path = job_dir / "newsletter_meta.json"
    payload = {
        "short_hash": jobs.compute_input_hash(short_path.read_text(encoding="utf-8")) if short_path.exists() else "",
        "meta_hash": jobs.compute_input_hash(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else "",
        "use_live_apis": use_live_apis,
    }
    manifest_path = job_dir / "visuals_manifest.json"
    if not force and manifest_path.exists() and not jobs.should_run_stage(job_id, "visuals", payload, jobs_root=jobs_root):
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    scene_assets: dict[str, str] = {}
    newsletter_assets: dict[str, dict[str, str]] = {}

    if short_path.exists():
        script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
        for scene in script.scenes:
            sid = scene.scene_id
            if scene.visual_type == "chart" and scene.chart_spec is not None:
                mp4_path = visuals_dir / f"scene_{sid:02d}_chart.mp4"
                render_animated_chart(scene.chart_spec, mp4_path, duration_sec=max(3.0, scene.computed_duration_sec), job_dir=job_dir)
                scene_assets[str(sid)] = str(mp4_path.relative_to(job_dir))
                continue

            out_png = visuals_dir / f"scene_{sid:02d}.png"
            generated = False
            if use_live_apis and scene.visual_type in {"ai_image", "ai_animated"} and scene.visual_prompt:
                generated = generate_gemini_image(scene.visual_prompt, out_png, aspect_ratio="9:16")
                if generated:
                    log_asset_right(
                        job_dir,
                        asset_path=str(out_png.relative_to(job_dir)),
                        asset_type=scene.visual_type,
                        source="Google Gemini (gemini-2.5-flash-image)",
                        license_name="AI Generated",
                        realistic_ai=True,
                    )
            elif use_live_apis and scene.visual_type == "photo" and scene.visual_prompt:
                photo_info = fetch_wikimedia_photo(scene.visual_prompt, out_png)
                if photo_info:
                    generated = True
                    log_asset_right(
                        job_dir,
                        asset_path=str(out_png.relative_to(job_dir)),
                        asset_type="photo",
                        source=photo_info["source_url"],
                        license_name=photo_info["license"],
                        attribution=photo_info["attribution"],
                        realistic_ai=False,
                    )

            if not generated:
                render_editorial_card(
                    title=scene.on_screen_text,
                    subtitle=scene.narration,
                    out_png=out_png,
                    width=1080,
                    height=1920,
                    badge=f"SCENE {sid:02d}",
                )
                log_asset_right(
                    job_dir,
                    asset_path=str(out_png.relative_to(job_dir)),
                    asset_type="editorial_card",
                    source="Margin Notes Pillow renderer",
                    license_name="Original visual generated by Margin Notes",
                    realistic_ai=False,
                )
            scene_assets[str(sid)] = str(out_png.relative_to(job_dir))

    if meta_path.exists():
        draft = NewsletterDraft.model_validate_json(meta_path.read_text(encoding="utf-8"))
        for slot in draft.visual_slots:
            out_png = visuals_dir / f"nl_{slot.slot_id}.png"
            attribution = ""
            if slot.kind == "chart" and slot.chart_spec is not None:
                render_static_chart(slot.chart_spec, out_png, vertical=False, job_dir=job_dir)
            elif use_live_apis and slot.kind == "photo":
                info = fetch_wikimedia_photo(slot.prompt_or_query, out_png)
                if info:
                    attribution = info["attribution"]
                    log_asset_right(
                        job_dir,
                        asset_path=str(out_png.relative_to(job_dir)),
                        asset_type="photo",
                        source=info["source_url"],
                        license_name=info["license"],
                        attribution=attribution,
                        realistic_ai=False,
                    )
                else:
                    render_editorial_card(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="PHOTO PLACEHOLDER")
            elif use_live_apis and slot.kind == "ai_image":
                if generate_gemini_image(slot.prompt_or_query, out_png, aspect_ratio="16:9"):
                    log_asset_right(
                        job_dir,
                        asset_path=str(out_png.relative_to(job_dir)),
                        asset_type="ai_image",
                        source="Google Gemini (gemini-2.5-flash-image)",
                        license_name="AI Generated",
                        realistic_ai=True,
                    )
                else:
                    render_editorial_card(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="ILLUSTRATION")
            else:
                render_editorial_card(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="DIAGRAM")
                log_asset_right(
                    job_dir,
                    asset_path=str(out_png.relative_to(job_dir)),
                    asset_type="diagram",
                    source="Margin Notes Pillow diagram",
                    license_name="Original visual generated by Margin Notes",
                    realistic_ai=False,
                )

            newsletter_assets[slot.slot_id] = {
                "path": str(out_png.relative_to(job_dir)),
                "caption": slot.caption,
                "attribution": attribution,
            }

    manifest = {
        "job_id": job_id,
        "scenes": scene_assets,
        "newsletter": newsletter_assets,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    jobs.mark_stage_done(
        job_id,
        "visuals",
        payload,
        artifacts=["visuals_manifest.json", "rights_log.json"],
        jobs_root=jobs_root,
    )
    return manifest
