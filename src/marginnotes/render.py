"""Pure-FFmpeg 9:16 vertical Short renderer (<200 MB RAM) (Steps 1.47-1.49).

Splices AI-animated MP4 clips, animated chart MP4 clips, and Ken Burns static
PNGs per scene, adds crisp on-screen headline badges, mixes voice + optional
royalty-free music (-20 dB) + CC0 SFX (-14 dB) with -14 LUFS loudness
normalization, and burns in English captions from captions.srt.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from marginnotes import jobs
from marginnotes.config import REPO_ROOT, load_config
from marginnotes.models import ShortScript
from marginnotes.rights import log_asset_right, parse_policy_allowlist


def _ffmpeg_has_filter(filter_name: str) -> bool:
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=True).stdout
        return f" {filter_name} " in out
    except Exception:
        return False


def _load_badge_font(size: int = 44) -> ImageFont.ImageFont:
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


def _create_badge_overlay_png(text: str, out_png: Path, width: int = 1080, height: int = 1920) -> Path:
    """Create a transparent RGBA PNG with a crisp top headline badge (font-safe on all FFmpeg builds)."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not text.strip():
        img.save(out_png)
        return out_png

    draw = ImageDraw.Draw(img)
    font = _load_badge_font(44)
    label = text.strip()[:60].upper()
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 34, 20
    x0 = max(48, (width - tw - 2 * pad_x) // 2)
    y0 = 150
    x1 = min(width - 48, x0 + tw + 2 * pad_x)
    y1 = y0 + th + 2 * pad_y

    draw.rounded_rectangle([x0, y0, x1, y1], radius=18, fill=(26, 26, 46, 220), outline=(233, 69, 96, 255), width=4)
    draw.text((x0 + pad_x, y0 + pad_y - 4), label, fill=(250, 248, 245, 255), font=font)
    img.save(out_png)
    return out_png


def _render_scene_clip(
    asset_path: Path,
    duration_sec: float,
    out_clip: Path,
    *,
    badge_png: Path | None = None,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> Path:
    """Render one normalized 1080x1920 30fps video clip (MP4 splice or Ken Burns PNG)."""
    frames = max(15, int(round(duration_sec * fps)))
    is_video = asset_path.suffix.lower() in {".mp4", ".mov", ".webm"}

    if is_video:
        base_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},setpts=PTS-STARTPTS"
        )
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(asset_path)]
    else:
        # Gentle Ken Burns zoom-in on 1080x1920 PNG
        base_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"zoompan=z='min(zoom+0.0006,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        )
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(asset_path)]

    if badge_png and badge_png.exists():
        cmd.extend(["-i", str(badge_png)])
        filter_complex = f"[0:v]{base_filter}[bg];[bg][1:v]overlay=0:0:eof_action=repeat[v]"
        cmd.extend(["-filter_complex", filter_complex, "-map", "[v]"])
    else:
        cmd.extend(["-vf", base_filter])

    cmd.extend(
        [
            "-t",
            f"{duration_sec:.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-an",
            str(out_clip),
        ]
    )
    subprocess.run(cmd, capture_output=True, check=True)
    return out_clip


def _pick_allowlisted_music() -> Path | None:
    music_dir = REPO_ROOT / "assets" / "music"
    allowlist = parse_policy_allowlist().get("music", set())
    if not music_dir.exists():
        return None
    for p in sorted(music_dir.iterdir()):
        if p.suffix.lower() in {".mp3", ".wav", ".m4a"}:
            if not allowlist or p.name in allowlist:
                return p
    return None


def _mix_audio_track(
    narration_wav: Path,
    out_audio_m4a: Path,
    *,
    music_path: Path | None = None,
    sfx_events: list[tuple[Path, float]] | None = None,
    music_db: float = -20.0,
    sfx_db: float = -14.0,
    target_lufs: float = -14.0,
) -> Path:
    """Mix narration + optional background music (-20 dB) + optional SFX (-14 dB) + loudnorm."""
    cmd = ["ffmpeg", "-y", "-i", str(narration_wav)]
    filter_parts: list[str] = ["[0:a]aformat=sample_rates=44100:channel_layouts=stereo[voice]"]
    mix_inputs = ["[voice]"]
    input_idx = 1

    if music_path and music_path.exists():
        cmd.extend(["-stream_loop", "-1", "-i", str(music_path)])
        filter_parts.append(f"[{input_idx}:a]volume={music_db}dB,aformat=sample_rates=44100:channel_layouts=stereo[bg]")
        mix_inputs.append("[bg]")
        input_idx += 1

    for sfx_path, start_sec in sfx_events or []:
        if not sfx_path.exists():
            continue
        delay_ms = max(0, int(round(start_sec * 1000)))
        cmd.extend(["-i", str(sfx_path)])
        tag = f"[sfx{input_idx}]"
        filter_parts.append(
            f"[{input_idx}:a]volume={sfx_db}dB,adelay={delay_ms}|{delay_ms},aformat=sample_rates=44100:channel_layouts=stereo{tag}"
        )
        mix_inputs.append(tag)
        input_idx += 1

    if len(mix_inputs) > 1:
        filter_parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2[mixed]"
        )
        final_in = "[mixed]"
    else:
        final_in = "[voice]"

    filter_parts.append(f"{final_in}loudnorm=I={target_lufs}:TP=-1.5:LRA=11[aout]")
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[aout]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_audio_m4a),
        ]
    )
    subprocess.run(cmd, capture_output=True, check=True)
    return out_audio_m4a


def render_short(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    burn_captions: bool = True,
    force: bool = False,
) -> Path:
    """Assemble final 1080x1920 30fps jobs/<id>/short.mp4 with pure FFmpeg."""
    cfg = load_config()
    vcfg = cfg.get("video", {})
    width = int(vcfg.get("width", 1080))
    height = int(vcfg.get("height", 1920))
    fps = int(vcfg.get("fps", 30))

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    script = ShortScript.model_validate_json((job_dir / "short.json").read_text(encoding="utf-8"))
    audio_manifest = json.loads((job_dir / "audio_manifest.json").read_text(encoding="utf-8"))
    visuals_manifest = json.loads((job_dir / "visuals_manifest.json").read_text(encoding="utf-8"))
    anim_manifest = (
        json.loads((job_dir / "animation_manifest.json").read_text(encoding="utf-8"))
        if (job_dir / "animation_manifest.json").exists()
        else {"animated_clips": {}}
    )

    payload = {
        "short_hash": jobs.compute_input_hash(script.model_dump()),
        "audio_hash": jobs.compute_input_hash(audio_manifest),
        "visuals_hash": jobs.compute_input_hash(visuals_manifest),
        "anim_hash": jobs.compute_input_hash(anim_manifest),
    }
    out_mp4 = job_dir / "short.mp4"
    if not force and out_mp4.exists() and not jobs.should_run_stage(job_id, "render", payload, jobs_root=jobs_root):
        return out_mp4

    render_dir = job_dir / "render_tmp"
    render_dir.mkdir(parents=True, exist_ok=True)
    duration_by_id = {int(s["scene_id"]): float(s["duration_sec"]) for s in audio_manifest["scenes"]}
    start_by_id = {int(s["scene_id"]): float(s["start_sec"]) for s in audio_manifest["scenes"]}

    try:
        scene_clips: list[Path] = []
        sfx_events: list[tuple[Path, float]] = []
        sfx_dir = REPO_ROOT / "assets" / "sfx"

        for scene in script.scenes:
            sid = scene.scene_id
            dur = duration_by_id.get(sid, scene.computed_duration_sec)
            anim_rel = anim_manifest.get("animated_clips", {}).get(str(sid))
            vis_rel = visuals_manifest.get("scenes", {}).get(str(sid))
            chosen_rel = anim_rel or vis_rel
            if not chosen_rel:
                raise FileNotFoundError(f"No visual asset found for scene {sid}")

            badge_png = render_dir / f"badge_{sid:02d}.png"
            _create_badge_overlay_png(scene.on_screen_text, badge_png, width=width, height=height)

            clip_path = render_dir / f"clip_{sid:02d}.mp4"
            _render_scene_clip(
                job_dir / chosen_rel,
                duration_sec=dur,
                out_clip=clip_path,
                badge_png=badge_png,
                width=width,
                height=height,
                fps=fps,
            )
            scene_clips.append(clip_path)

            if scene.sfx != "none" and sfx_dir.exists():
                for ext in (".wav", ".mp3"):
                    cand = sfx_dir / f"{scene.sfx}{ext}"
                    if cand.exists():
                        sfx_events.append((cand, start_by_id.get(sid, 0.0)))
                        log_asset_right(
                            job_dir,
                            asset_path=f"assets/sfx/{cand.name}",
                            asset_type="sfx",
                            source="POLICY_AND_RIGHTS.md allowlist",
                            license_name="CC0",
                        )
                        break

        # Concatenate video scenes cleanly
        concat_list = render_dir / "video_concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in scene_clips) + "\n",
            encoding="utf-8",
        )
        stitched_video = render_dir / "stitched_video.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(stitched_video),
            ],
            capture_output=True,
            check=True,
        )

        # Mix audio with optional allowlisted music + SFX + -14 LUFS loudnorm
        music_path = _pick_allowlisted_music()
        if music_path:
            log_asset_right(
                job_dir,
                asset_path=f"assets/music/{music_path.name}",
                asset_type="music",
                source="POLICY_AND_RIGHTS.md allowlist",
                license_name="Royalty-Free",
            )
        mixed_audio = render_dir / "mixed_audio.m4a"
        _mix_audio_track(
            job_dir / audio_manifest["full_audio_path"],
            mixed_audio,
            music_path=music_path,
            sfx_events=sfx_events,
            music_db=float(vcfg.get("music_db", -20.0)),
            sfx_db=float(vcfg.get("sfx_db", -14.0)),
            target_lufs=float(vcfg.get("target_lufs", -14.0)),
        )

        # Final mux + optional burned-in English subtitles
        srt_path = job_dir / "captions.srt"
        if burn_captions and srt_path.exists() and _ffmpeg_has_filter("subtitles"):
            escaped_srt = str(srt_path.resolve()).replace("\\", "\\\\").replace(":", "\\:")
            style = "FontName=Arial,FontSize=16,PrimaryColour=&H00FFFFFF,OutlineColour=&H001A1A2E,Outline=2,Alignment=2,MarginV=140"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(stitched_video),
                    "-i",
                    str(mixed_audio),
                    "-vf",
                    f"subtitles='{escaped_srt}':force_style='{style}'",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "libx264",
                    "-crf",
                    str(vcfg.get("crf", 20)),
                    "-preset",
                    str(vcfg.get("preset", "medium")),
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(out_mp4),
                ],
                capture_output=True,
                check=True,
            )
        else:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(stitched_video),
                    "-i",
                    str(mixed_audio),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(out_mp4),
                ],
                capture_output=True,
                check=True,
            )

        jobs.mark_stage_done(job_id, "render", payload, artifacts=["short.mp4"], jobs_root=jobs_root)
        return out_mp4
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "render", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
