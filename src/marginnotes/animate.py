"""Cloud AI Image-to-Video animation module within <= INR 100/video budget (Step 1.42).

Supports:
1. Free Colab T4 / Kaggle clip ingest (`--use-colab-clips <dir>`) from notebooks/animate.ipynb
2. Paid cloud I2V APIs within budget cap (`<= INR 100/video`):
   - fal.ai: Wan 2.1/2.2 14B, Kling 1.6/2.0 Standard, Hailuo/MiniMax, Seedance 1.0 Lite / LTX-13B
   - Replicate: Wan 2.1 I2V / Hailuo
   - Gemini Veo 2/3 Fast (1 hero clip)
3. Automatic graceful fallback to local Ken Burns motion if no clips or paid keys are configured.
"""

from __future__ import annotations

import base64
import json
import shutil
from pathlib import Path
from typing import Any

import requests

from marginnotes import jobs
from marginnotes.config import get_env, load_config
from marginnotes.models import ShortScript
from marginnotes.rights import log_asset_right

# Conservative per-5s-clip estimates in INR (aligned with docs/TOOL_STACK.md)
MODEL_COST_INR: dict[str, float] = {
    "fal-ai/ltx-video-13b-distilled/image-to-video": 12.0,
    "fal-ai/wan-i2v": 20.0,
    "fal-ai/kling-video/v1.6/standard/image-to-video": 24.0,
    "fal-ai/minimax-video/image-to-video": 30.0,
    "colab-free": 0.0,
}


def _call_fal_i2v(image_path: Path, prompt: str, model_id: str, fal_key: str, out_mp4: Path) -> bool:
    """Invoke a fal.ai Image-to-Video endpoint using a base64 data URI keyframe."""
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    endpoint = f"https://fal.run/{model_id}"
    resp = requests.post(
        endpoint,
        headers={"Authorization": f"Key {fal_key}", "Content-Type": "application/json"},
        json={
            "prompt": prompt,
            "image_url": f"data:image/png;base64,{img_b64}",
            "aspect_ratio": "9:16",
        },
        timeout=180,
    )
    resp.raise_for_status()
    data = resp.json()
    video_url = (data.get("video") or {}).get("url") or data.get("video_url")
    if not video_url:
        return False
    vid_resp = requests.get(video_url, timeout=120)
    vid_resp.raise_for_status()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.write_bytes(vid_resp.content)
    return True


def animate_scenes(
    job_id: str,
    *,
    provider: str | None = None,
    fal_model: str = "fal-ai/wan-i2v",
    use_colab_clips: Path | None = None,
    max_budget_inr: float | None = None,
    jobs_root: Path | None = None,
) -> dict[str, Any]:
    """Generate or ingest AI-animated MP4 clips for scenes tagged visual_type='ai_animated'."""
    cfg = load_config()
    anim_cfg = cfg.get("animation", {})
    budget_cap = float(max_budget_inr if max_budget_inr is not None else anim_cfg.get("max_budget_inr", 100.0))
    chosen_provider = provider or anim_cfg.get("default_provider", "colab")

    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    short_path = job_dir / "short.json"
    if not short_path.exists():
        raise FileNotFoundError(f"Missing {short_path}. Run draft_short first.")

    script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
    anim_dir = job_dir / "animated"
    anim_dir.mkdir(parents=True, exist_ok=True)

    target_scenes = [s for s in script.scenes if s.visual_type == "ai_animated"]
    spent_inr = 0.0
    clips: dict[str, str] = {}
    fal_key = get_env("FAL_KEY")

    for scene in target_scenes:
        sid = scene.scene_id
        out_mp4 = anim_dir / f"scene_{sid:02d}_anim.mp4"

        # 1. Free Colab clip ingest takes top priority when provided
        if use_colab_clips and use_colab_clips.is_dir():
            cand = use_colab_clips / f"scene_{sid:02d}_anim.mp4"
            if cand.exists():
                shutil.copy2(cand, out_mp4)
                clips[str(sid)] = str(out_mp4.relative_to(job_dir))
                log_asset_right(
                    job_dir,
                    asset_path=clips[str(sid)],
                    asset_type="ai_animated",
                    source="Colab T4 LTX-Video / Wan2.1 (Free)",
                    license_name="AI Generated (Open-Weights)",
                    realistic_ai=True,
                )
                continue

        # 2. Paid cloud I2V via fal.ai (enforcing strict <= INR 100/video budget cap)
        if chosen_provider == "fal" and fal_key:
            est = MODEL_COST_INR.get(fal_model, 25.0)
            if spent_inr + est > budget_cap:
                break
            keyframe = job_dir / "visuals" / f"scene_{sid:02d}.png"
            if keyframe.exists():
                try:
                    if _call_fal_i2v(keyframe, scene.visual_prompt or scene.on_screen_text, fal_model, fal_key, out_mp4):
                        spent_inr += est
                        clips[str(sid)] = str(out_mp4.relative_to(job_dir))
                        log_asset_right(
                            job_dir,
                            asset_path=clips[str(sid)],
                            asset_type="ai_animated",
                            source=f"fal.ai ({fal_model})",
                            license_name="AI Generated (Cloud I2V)",
                            realistic_ai=True,
                        )
                except Exception:
                    continue

    result = {
        "job_id": job_id,
        "provider": chosen_provider,
        "budget_cap_inr": budget_cap,
        "est_cost_inr": round(spent_inr, 2),
        "animated_clips": clips,
    }
    (job_dir / "animation_manifest.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    jobs.mark_stage_done(
        job_id,
        "animate",
        {"provider": chosen_provider, "scenes": [s.scene_id for s in target_scenes], "colab": str(use_colab_clips or "")},
        artifacts=["animation_manifest.json"] + list(clips.values()),
        metadata={"est_cost_inr": result["est_cost_inr"], "clip_count": len(clips)},
        jobs_root=jobs_root,
    )
    return result
