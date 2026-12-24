# Margin Notes — Tool Stack (Free-First + Optional ₹100/Video AI Animation)

| Layer | Tool | Cost / Notes |
| :--- | :--- | :--- |
| Desktop Web App | Local FastAPI + clean HTML/JS (`src/marginnotes/app.py` + Mac launcher) | ₹0 local; drives topics, 2-gate iteration loops, subscriber emails, and publishing |
| LLM & Research | Gemini API (`gemini-2.5-flash`) | ₹0 free tier; key in `.env` |
| Control Panel & Subscribers | Google Sheets (`Topics`, `Drafts`, `Log`, `Subscribers`) | ₹0 via Google Service Account (`secrets/sa.json`) |
| Voice (Primary) | Chatterbox TTS (`notebooks/colab_gpu_worker.ipynb` or `notebooks/voice.ipynb`, English voice clone) | ₹0 on personal Colab T4 via Google Drive sync (offloaded from 8 GB M2 Mac) |
| Voice (Dev Fallback) | `edge-tts` (`en-IN-PrabhatNeural` / English neural voice) | ₹0 local CLI |
| Newsletter & Scene Visuals | `gemini-2.5-flash-image` + Pillow cards + Mermaid diagrams + attributed photos | ₹0 free tier / local |
| AI Animation (20–30% of Short, ~15–25s) | **Free (Default):** Colab T4 / Kaggle T4 (`notebooks/colab_gpu_worker.ipynb` or `notebooks/animate.ipynb`, `SVD-XT fp16`, 4.20 GB ungated safetensors) with automatic Google Drive sync (`marginnotes colab-prep`)<br>**Paid Cloud I2V Fallback (~₹40–₹100/video):** `Wan 2.1/2.2 14B`, `Kling 1.6/2.0`, `Hailuo/MiniMax`, `Seedance 1.0 Lite / LTX-13B`, `Veo 2/3 Fast` (via fal.ai / Replicate / Gemini API when `FAL_KEY` is set) | ₹0 free Colab/Kaggle default, or ≤₹100/video for showcase-grade cloud I2V clips |
| Charts | `matplotlib` static PNGs (newsletter) + animated 1080×1920 MP4 (Short) | ₹0 local |
| Assembly & Mixing | Pure FFmpeg + ffprobe (optional `notebooks/render_colab.ipynb` fallback) | ₹0 local (`<200 MB RAM`) or free Colab |
| Newsletter Host | GitHub Pages via `.github/workflows/pages.yml` (`site/`) | ₹0 public repo |
| Newsletter Email Delivery | `email_newsletter.py` (Gmail SMTP App Password or Resend free tier) | ₹0 (up to 100–500 emails/day free) |
| Video Publishing | YouTube Data API v3 | ₹0 (YT private until audit) |

## Cloud AI Animation Options (Target: 15–25s per 60–90s Short, Budget ≤ ₹100/Video)
Using **Image-to-Video (I2V)** from our `gemini-2.5-flash-image` / FLUX keyframes keeps visual style consistent across the newsletter and Short while keeping costs predictable (3–4 × 5s clips = 15–20s):

| Model | Where to Run | Est. Cost (per 5s clip) | Est. Cost (20s / 4 clips) | Best For |
| :--- | :--- | :--- | :--- | :--- |
| **Wan 2.1 / 2.2 (14B) I2V** | fal.ai / Replicate | ~₹15–₹25 | ~₹60–₹100 | Cinematic motion, strong prompt & keyframe fidelity |
| **Kling 1.6 / 2.0 Standard I2V** | fal.ai | ~₹20–₹25 | ~₹80–₹100 | Smooth camera moves, realistic physics, flagship polish |
| **Hailuo / MiniMax Video-01 / 02** | fal.ai / Replicate | ~₹25–₹35 (6s) | ~₹75–₹100 (18s) | Crisp editorial/illustrative storytelling |
| **Seedance 1.0 Lite / LTX-Video 13B** | fal.ai | ~₹8–₹15 | ~₹35–₹60 | Fast generation, sharp motion well under ₹100 |
| **Veo 2 / Veo 3 Fast** | Gemini API / AI Studio | ~₹75–₹100 (1×5s hero) | Use for 1 hero shot | Flagship hero opener paired with cheaper/free clips |
| **SVD-XT (`fp16`, 4.20 GB ungated)** | Personal Colab T4 / Kaggle T4 | ₹0 | ₹0 | Fast, T4-safe I2V (~45s download, fits 12.7 GB RAM + 15 GB VRAM without 19 GB T5 encoder) |
