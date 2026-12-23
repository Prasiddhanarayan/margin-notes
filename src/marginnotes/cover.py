"""Pillow 9:16 Short cover thumbnail and 16:9 newsletter hero card generator (Step 1.50)."""

from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from marginnotes import jobs


def _font(size: int) -> ImageFont.ImageFont:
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


def render_cover_image(
    title: str,
    subtitle: str,
    out_path: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    tag: str = "MARGIN NOTES",
) -> Path:
    """Generate a high-contrast Margin Notes cover thumbnail (9:16 or 16:9)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), color=(26, 26, 46))
    draw = ImageDraw.Draw(img)

    # Diagonal / geometric editorial accent strips
    draw.rectangle([0, 0, width, 20], fill=(233, 69, 96))
    draw.rectangle([0, height - 20, width, height], fill=(78, 204, 163))

    pad = 84 if height > width else 76
    draw.rounded_rectangle(
        [pad - 24, pad, width - (pad - 24), height - pad],
        radius=32,
        outline=(57, 72, 103),
        width=4,
    )

    tag_font = _font(36 if height > width else 28)
    title_font = _font(86 if height > width else 64)
    sub_font = _font(42 if height > width else 32)

    draw.text((pad + 12, pad + 56), tag.upper(), fill=(233, 69, 96), font=tag_font)
    draw.rectangle([pad + 12, pad + 114, pad + 180, pad + 124], fill=(233, 69, 96))

    wrapped_title = textwrap.fill(title.strip(), width=18 if height > width else 28)
    draw.multiline_text(
        (pad + 12, pad + 170),
        wrapped_title,
        fill=(250, 248, 245),
        font=title_font,
        spacing=22,
    )

    if subtitle.strip():
        wrapped_sub = textwrap.fill(subtitle.strip()[:180], width=32 if height > width else 52)
        sub_y = int(height * 0.64) if height > width else int(height * 0.66)
        draw.multiline_text(
            (pad + 12, sub_y),
            wrapped_sub,
            fill=(184, 193, 236),
            font=sub_font,
            spacing=14,
        )

    img.save(out_path, format="PNG")
    return out_path


def generate_covers(job_id: str, *, jobs_root: Path | None = None) -> dict[str, Path]:
    """Generate both cover.png (9:16 Short) and hero.png (16:9 Newsletter) for a job."""
    job_data = jobs.load_job(job_id, jobs_root=jobs_root)
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)

    title = str(job_data.get("topic", job_id))
    subtitle = str(job_data.get("angle", ""))

    cover_path = render_cover_image(title, subtitle, job_dir / "cover.png", width=1080, height=1920, tag="MARGIN NOTES SHORT")
    hero_path = render_cover_image(title, subtitle, job_dir / "hero.png", width=1280, height=720, tag="MARGIN NOTES ISSUE")

    jobs.mark_stage_done(
        job_id,
        "cover",
        {"title": title, "subtitle": subtitle},
        artifacts=["cover.png", "hero.png"],
        jobs_root=jobs_root,
    )
    return {"cover": cover_path, "hero": hero_path}
