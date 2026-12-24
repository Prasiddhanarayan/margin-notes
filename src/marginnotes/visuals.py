"""Visual generator for newsletter & Short scenes (Step 1.41 + Step 1.43).

Produces:
- Gemini native AI images (`gemini-2.5-flash-image` / fallback image models) when billing/quota is active
- Real, high-resolution, attributed editorial photos from Wikimedia Commons (auto center-cropped to 16:9 or 9:16)
- Clean warm-paper conceptual flow diagrams (zero overlapping text, dynamic textbbox measurement)
- Refined editorial quote/title cards as offline test fallback
Logs every asset into jobs/<id>/rights_log.json automatically.
"""

from __future__ import annotations

import base64
import io
import json
import re
import textwrap
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from marginnotes import jobs
from marginnotes.charts import render_animated_chart, render_static_chart
from marginnotes.config import get_env, load_config
from marginnotes.models import NewsletterDraft, ShortScript
from marginnotes.rights import log_asset_right

USER_AGENT = "MarginNotesVisuals/0.2 (+https://github.com/Prasiddhanarayan/margin-notes)"

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "and", "or", "by", "from",
    "vertical", "horizontal", "9:16", "16:9", "cinematic", "shot", "image", "photo", "style",
    "high", "contrast", "editorial", "illustration", "conceptual", "visual", "showing", "smooth",
    "camera", "pan", "photorealistic", "modern", "minimalist", "clean", "magazine", "art", "moody",
    "natural", "lighting", "warm", "tones", "tone", "bright", "daylight", "rendering", "abstract",
    "animation", "motion", "graphics", "graphic", "representing", "corporate", "overlay", "subtle",
    "slow", "effect", "stunning", "split", "cozy", "immaculate", "classical", "vintage", "archival",
    "sepia", "well", "designed", "glowing", "portrait", "architectural", "branding", "publication",
    "button", "call", "action", "top", "below", "above", "left", "right", "into", "around", "looking",
    "thoughtful", "bustling", "chaotic", "crowded", "creating", "illustrating", "early", "setting",
    "video", "quality", "lines", "network", "wide", "angle", "close", "dramatic",
}

OFFTOPIC_FILENAME_TOKENS = {
    "galaxy", "nebula", "guitar", "mohn", "poppy", "butterfly", "mushroom",
    "frontispiece", "coat_of_arms", "flag_of", "icon", "diagram_of",
}


def _load_font(size: int, *, serif: bool = False, bold: bool = True) -> ImageFont.ImageFont:
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Georgia Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/System/Library/Fonts/NewYork.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ]
        if serif
        else [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    )
    for candidate in candidates:
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_to_pixel_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_px: int) -> str:
    words = text.split()
    if not words:
        return ""
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_px:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return "\n".join(lines)


def _extract_photo_queries(prompt: str, fallback_title: str = "") -> list[str]:
    """Derive 3-4 clean Wikimedia Commons search queries (progressively broader) from a visual prompt."""
    clean = re.sub(r"[^a-zA-Z0-9\s]", " ", prompt)
    tokens = [t for t in clean.split() if len(t) > 2 and t.lower() not in STOPWORDS]
    queries: list[str] = []
    if len(tokens) >= 3:
        queries.append(" ".join(tokens[:3]))
    if len(tokens) >= 2:
        queries.append(" ".join(tokens[:2]))
    if len(tokens) >= 4:
        queries.append(" ".join(tokens[1:4]))
    if fallback_title:
        fb_tokens = [t for t in re.sub(r"[^a-zA-Z0-9\s]", " ", fallback_title).split() if len(t) > 2 and t.lower() not in STOPWORDS]
        if len(fb_tokens) >= 2:
            queries.append(" ".join(fb_tokens[:3]))
    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for q in queries:
        ql = q.lower().strip()
        if ql and ql not in seen:
            seen.add(ql)
            out.append(q.strip())
    return out or ["New Delhi street"]


def _crop_and_grade_photo(raw_bytes: bytes, out_path: Path, *, width: int, height: int) -> bool:
    """Open downloaded photo, smart center-crop to target aspect ratio, apply subtle editorial grade."""
    try:
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        if img.width < 400 or img.height < 300:
            return False
        fitted = ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
        # Subtle warm contrast polish for cohesive editorial feel
        fitted = ImageEnhance.Contrast(fitted).enhance(1.06)
        fitted = ImageEnhance.Color(fitted).enhance(1.04)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fitted.save(out_path, format="PNG")
        return True
    except Exception:
        return False


def render_concept_diagram(
    title: str,
    description: str,
    out_png: Path,
    *,
    width: int = 1280,
    height: int = 720,
    badge: str = "MARGIN NOTES · FRAMEWORK",
) -> Path:
    """Render a clean, warm-paper editorial conceptual diagram with structured boxes and arrows."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    bg = (247, 244, 238)       # Warm editorial paper
    card_bg = (255, 255, 255)  # Crisp card
    ink = (30, 32, 42)         # Smooth charcoal ink
    muted = (96, 102, 114)     # Warm slate
    accent = (200, 75, 49)     # Terracotta editorial accent
    border = (224, 218, 208)   # Soft paper divider
    pill_bg = (244, 233, 228)  # Soft accent tint

    img = Image.new("RGB", (width, height), color=bg)
    draw = ImageDraw.Draw(img)

    is_vertical = height > width
    pad = 64 if is_vertical else 56

    badge_font = _load_font(26 if is_vertical else 20, serif=False, bold=True)
    title_font = _load_font(54 if is_vertical else 38, serif=True, bold=True)
    node_title_font = _load_font(34 if is_vertical else 24, serif=False, bold=True)
    node_body_font = _load_font(28 if is_vertical else 20, serif=False, bold=False)
    footer_font = _load_font(22 if is_vertical else 17, serif=False, bold=False)

    # Top accent bar + badge
    draw.rectangle([pad, pad, pad + 88, pad + 7], fill=accent)
    draw.text((pad, pad + 20), badge.upper(), fill=accent, font=badge_font)

    # Dynamic title measurement (never overlaps below)
    max_title_px = width - 2 * pad
    wrapped_title = _wrap_to_pixel_width(draw, title.strip() or "Structural Framework", title_font, max_title_px)
    title_y = pad + 56
    draw.multiline_text((pad, title_y), wrapped_title, fill=ink, font=title_font, spacing=10)
    t_bbox = draw.multiline_textbbox((pad, title_y), wrapped_title, font=title_font, spacing=10)
    content_top = t_bbox[3] + (44 if is_vertical else 32)

    # Split description into 3 clean conceptual stages (Driver A, Driver B, Outcome)
    parts = [p.strip(" .;-") for p in re.split(r"(?:\(\d\)|;|->|→|\n|\.\s+)", description) if len(p.strip()) > 8]
    if len(parts) < 3:
        # Fallback clean 3-beat breakdown from title/description
        chunks = textwrap.wrap(description.strip() or title.strip(), width=64)
        parts = (chunks + ["Structural incentives shape daily public behavior", "Outcome: visible gap between private warmth and public norms"])[:3]
    nodes = [
        ("01 · ROOT DRIVER", parts[0][:110]),
        ("02 · MECHANISM", parts[1][:110]),
        ("03 · SYSTEM OUTCOME", parts[2][:110]),
    ]

    footer_y = height - pad - 24
    avail_h = max(240, footer_y - content_top - 28)

    if is_vertical:
        gap = 36
        box_h = min(310, (avail_h - gap * 2) // 3)
        box_w = width - 2 * pad
        y = content_top
        for idx, (label, text_val) in enumerate(nodes):
            fill_c = pill_bg if idx == 2 else card_bg
            outline_c = accent if idx == 2 else border
            draw.rounded_rectangle([pad, y, pad + box_w, y + box_h], radius=22, fill=fill_c, outline=outline_c, width=3)
            draw.text((pad + 32, y + 26), label, fill=accent, font=node_title_font)
            body_wrap = _wrap_to_pixel_width(draw, text_val, node_body_font, box_w - 64)
            draw.multiline_text((pad + 32, y + 78), body_wrap, fill=ink, font=node_body_font, spacing=10)
            if idx < 2:
                # Downward arrow
                cx = width // 2
                ay1 = y + box_h + 6
                ay2 = y + box_h + gap - 8
                draw.line([(cx, ay1), (cx, ay2)], fill=accent, width=5)
                draw.polygon([(cx - 12, ay2 - 12), (cx + 12, ay2 - 12), (cx, ay2 + 2)], fill=accent)
            y += box_h + gap
    else:
        gap = 40
        box_w = (width - 2 * pad - gap * 2) // 3
        box_h = min(340, avail_h)
        y = content_top + max(0, (avail_h - box_h) // 2)
        x = pad
        for idx, (label, text_val) in enumerate(nodes):
            fill_c = pill_bg if idx == 2 else card_bg
            outline_c = accent if idx == 2 else border
            draw.rounded_rectangle([x, y, x + box_w, y + box_h], radius=18, fill=fill_c, outline=outline_c, width=2)
            draw.text((x + 24, y + 24), label, fill=accent, font=node_title_font)
            body_wrap = _wrap_to_pixel_width(draw, text_val, node_body_font, box_w - 48)
            draw.multiline_text((x + 24, y + 66), body_wrap, fill=ink, font=node_body_font, spacing=9)
            if idx < 2:
                cy = y + box_h // 2
                ax1 = x + box_w + 6
                ax2 = x + box_w + gap - 8
                draw.line([(ax1, cy), (ax2, cy)], fill=accent, width=4)
                draw.polygon([(ax2 - 10, cy - 10), (ax2 - 10, cy + 10), (ax2 + 2, cy)], fill=accent)
            x += box_w + gap

    draw.text((pad, footer_y), "Margin Notes · Conceptual Diagram (Qualitative — No Synthetic Metrics)", fill=muted, font=footer_font)
    img.save(out_png, format="PNG")
    return out_png


def render_editorial_card(
    title: str,
    subtitle: str,
    out_png: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    badge: str = "MARGIN NOTES",
) -> Path:
    """Create a clean, zero-overlap warm-editorial Pillow card as offline fallback."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    bg = (247, 244, 238)
    ink = (28, 30, 38)
    muted = (92, 96, 108)
    accent = (200, 75, 49)
    border = (220, 214, 204)

    img = Image.new("RGB", (width, height), color=bg)
    draw = ImageDraw.Draw(img)

    is_vertical = height > width
    pad = 84 if is_vertical else 72
    draw.rounded_rectangle([pad // 2, pad // 2, width - pad // 2, height - pad // 2], radius=24, outline=border, width=3)
    draw.rectangle([pad, pad + 16, pad + 110, pad + 24], fill=accent)

    badge_font = _load_font(30 if is_vertical else 22, serif=False, bold=True)
    title_font = _load_font(62 if is_vertical else 44, serif=True, bold=True)
    body_font = _load_font(36 if is_vertical else 25, serif=False, bold=False)

    draw.text((pad, pad + 44), badge.upper(), fill=accent, font=badge_font)

    max_px = width - 2 * pad
    title_y = pad + (116 if is_vertical else 96)
    wrapped_title = _wrap_to_pixel_width(draw, title.strip() or "Margin Notes Analysis", title_font, max_px)
    draw.multiline_text((pad, title_y), wrapped_title, fill=ink, font=title_font, spacing=14)
    t_bbox = draw.multiline_textbbox((pad, title_y), wrapped_title, font=title_font, spacing=14)

    if subtitle.strip():
        sub_y = t_bbox[3] + (48 if is_vertical else 32)
        draw.line([(pad, sub_y - 20), (pad + 140, sub_y - 20)], fill=border, width=3)
        wrapped_sub = _wrap_to_pixel_width(draw, subtitle.strip()[:280], body_font, max_px)
        draw.multiline_text((pad, sub_y), wrapped_sub, fill=muted, font=body_font, spacing=12)

    draw.text((pad, height - pad - 24), "Margin Notes — Editorial Edition", fill=muted, font=badge_font)
    img.save(out_png, format="PNG")
    return out_png


def generate_gemini_image(
    prompt: str,
    out_png: Path,
    *,
    aspect_ratio: str = "9:16",
    errors_out: list[str] | None = None,
) -> bool:
    """Attempt native Gemini image generation across configured & fallback image models."""
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        return False

    cfg = load_config()
    primary = cfg.get("gemini", {}).get("image_model", "gemini-2.5-flash-image")
    candidates = [primary]
    for fb in ("gemini-3.1-flash-lite-image", "gemini-2.5-flash-image"):
        if fb not in candidates:
            candidates.append(fb)

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
    except Exception as exc:
        if errors_out is not None:
            errors_out.append(f"Gemini client init failed: {exc}")
        return False

    for model_name in candidates:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=f"{prompt}. Clean modern editorial magazine illustration, aspect ratio {aspect_ratio}, no text or watermarks.",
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
        except Exception as exc:
            if errors_out is not None:
                errors_out.append(f"{model_name}: {str(exc)[:140]}")
            if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
                # Quota exhausted across free-tier image models; stop retrying immediately
                break
    return False


def fetch_wikimedia_photo(
    query: str,
    out_path: Path,
    *,
    width: int = 1280,
    height: int = 720,
    timeout: int = 15,
    fallback_title: str = "",
) -> dict[str, str] | None:
    """Fetch a real royalty-free / CC photo from Wikimedia Commons and crop cleanly to target size."""
    import time

    queries = _extract_photo_queries(query, fallback_title=fallback_title)
    for q in queries:
        try:
            search_url = (
                "https://commons.wikimedia.org/w/api.php"
                f"?action=query&generator=search&gsrsearch={quote(q)}&gsrnamespace=6&gsrlimit=8"
                "&prop=imageinfo&iiprop=url|mime|extmetadata&iiurlwidth=1600&format=json"
            )
            resp = requests.get(search_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            resp.raise_for_status()
            pages = resp.json().get("query", {}).get("pages", {})
        except Exception:
            continue

        q_tokens = {t.lower() for t in re.findall(r"[a-zA-Z0-9]+", q) if len(t) > 2}
        # Rank candidate pages so filenames that share concrete query tokens come first
        ranked_pages = sorted(
            pages.values(),
            key=lambda p: sum(1 for tok in q_tokens if tok in str(p.get("title", "")).lower()),
            reverse=True,
        )
        for page in ranked_pages:
            title_low = str(page.get("title", "")).lower()
            if any(bad in title_low and bad not in q_tokens for bad in OFFTOPIC_FILENAME_TOKENS):
                continue
            infos = page.get("imageinfo", [])
            if not infos:
                continue
            info = infos[0]
            mime = str(info.get("mime", "")).lower()
            if mime and mime not in {"image/jpeg", "image/png", "image/webp"}:
                continue
            img_url = info.get("thumburl") or info.get("url", "")
            if not img_url:
                continue
            meta = info.get("extmetadata", {})
            license_name = re.sub(r"<[^>]+>", "", meta.get("LicenseShortName", {}).get("value", "CC / Public Domain")).strip()
            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "Wikimedia Commons contributor")).strip()[:80]
            try:
                time.sleep(0.25)
                img_resp = requests.get(img_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
                img_resp.raise_for_status()
                if _crop_and_grade_photo(img_resp.content, out_path, width=width, height=height):
                    return {
                        "source_url": info.get("descriptionurl", img_url),
                        "license": license_name,
                        "attribution": f"Photo: {artist} via Wikimedia Commons ({license_name})",
                    }
            except Exception:
                continue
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
    warnings: list[str] = []
    gemini_image_blocked = False

    if short_path.exists():
        script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
        for scene in script.scenes:
            sid = scene.scene_id
            if scene.visual_type == "chart" and scene.chart_spec is not None and scene.chart_spec.source_url.strip():
                mp4_path = visuals_dir / f"scene_{sid:02d}_chart.mp4"
                render_animated_chart(scene.chart_spec, mp4_path, duration_sec=max(3.0, scene.computed_duration_sec), job_dir=job_dir)
                scene_assets[str(sid)] = str(mp4_path.relative_to(job_dir))
                continue

            out_png = visuals_dir / f"scene_{sid:02d}.png"
            generated = False

            if scene.visual_type == "diagram":
                render_concept_diagram(
                    title=scene.on_screen_text,
                    description=scene.visual_prompt or scene.narration,
                    out_png=out_png,
                    width=1080,
                    height=1920,
                    badge=f"SCENE {sid:02d} · FRAMEWORK",
                )
                log_asset_right(
                    job_dir,
                    asset_path=str(out_png.relative_to(job_dir)),
                    asset_type="diagram",
                    source="Margin Notes Conceptual Diagram Renderer",
                    license_name="Original visual generated by Margin Notes",
                    realistic_ai=False,
                )
                generated = True

            if not generated and use_live_apis and scene.visual_type in {"ai_image", "ai_animated"} and scene.visual_prompt and not gemini_image_blocked:
                errs: list[str] = []
                generated = generate_gemini_image(scene.visual_prompt, out_png, aspect_ratio="9:16", errors_out=errs)
                if generated:
                    log_asset_right(
                        job_dir,
                        asset_path=str(out_png.relative_to(job_dir)),
                        asset_type=scene.visual_type,
                        source="Google Gemini Image",
                        license_name="AI Generated",
                        realistic_ai=True,
                    )
                elif any("429" in e or "RESOURCE_EXHAUSTED" in e for e in errs):
                    gemini_image_blocked = True
                    warnings.append("Gemini image API quota exhausted (Free Tier limit=0); falling back to real Wikimedia Commons editorial photography.")

            # Smart fallback: real Wikimedia Commons editorial photography instead of text cards
            if not generated and use_live_apis and (scene.visual_prompt or scene.on_screen_text):
                photo_info = fetch_wikimedia_photo(
                    scene.visual_prompt or scene.on_screen_text,
                    out_png,
                    width=1080,
                    height=1920,
                    fallback_title=scene.on_screen_text,
                )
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
            if slot.kind == "chart" and slot.chart_spec is not None and slot.chart_spec.source_url.strip():
                render_static_chart(slot.chart_spec, out_png, vertical=False, job_dir=job_dir)
            elif slot.kind == "diagram":
                render_concept_diagram(
                    title=slot.caption,
                    description=slot.prompt_or_query or slot.caption,
                    out_png=out_png,
                    width=1280,
                    height=720,
                    badge="MARGIN NOTES · STRUCTURAL DIAGRAM",
                )
                log_asset_right(
                    job_dir,
                    asset_path=str(out_png.relative_to(job_dir)),
                    asset_type="diagram",
                    source="Margin Notes Conceptual Diagram Renderer",
                    license_name="Original visual generated by Margin Notes",
                    realistic_ai=False,
                )
            elif use_live_apis and slot.kind == "ai_image":
                generated = False
                if not gemini_image_blocked:
                    errs = []
                    generated = generate_gemini_image(slot.prompt_or_query, out_png, aspect_ratio="16:9", errors_out=errs)
                    if generated:
                        log_asset_right(
                            job_dir,
                            asset_path=str(out_png.relative_to(job_dir)),
                            asset_type="ai_image",
                            source="Google Gemini Image",
                            license_name="AI Generated",
                            realistic_ai=True,
                        )
                    elif any("429" in e or "RESOURCE_EXHAUSTED" in e for e in errs):
                        gemini_image_blocked = True
                        if not warnings:
                            warnings.append("Gemini image API quota exhausted (Free Tier limit=0); falling back to real Wikimedia Commons editorial photography.")
                if not generated:
                    info = fetch_wikimedia_photo(
                        slot.prompt_or_query,
                        out_png,
                        width=1280,
                        height=720,
                        fallback_title=slot.caption,
                    )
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
                        render_editorial_card(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="EDITORIAL FIGURE")
            elif use_live_apis and slot.kind == "photo":
                info = fetch_wikimedia_photo(slot.prompt_or_query, out_png, width=1280, height=720, fallback_title=slot.caption)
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
                    render_editorial_card(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="EDITORIAL PHOTO")
            else:
                render_concept_diagram(slot.caption, slot.prompt_or_query, out_png, width=1280, height=720, badge="MARGIN NOTES · DIAGRAM")

            newsletter_assets[slot.slot_id] = {
                "path": str(out_png.relative_to(job_dir)),
                "caption": slot.caption,
                "attribution": attribution,
            }

    manifest = {
        "job_id": job_id,
        "scenes": scene_assets,
        "newsletter": newsletter_assets,
        "warnings": warnings,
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
