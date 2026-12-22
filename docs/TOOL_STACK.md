# Margin Notes — Tool Stack (Free-First)

| Layer | Tool | Cost / Notes |
| :--- | :--- | :--- |
| LLM & Research | Gemini API (`gemini-2.5-flash`) | ₹0 free tier; key in `.env` |
| Control Panel | Google Sheets (`Topics`, `Drafts`, `Log`) | ₹0 via Google Service Account (`secrets/sa.json`) |
| Voice (Primary) | Chatterbox TTS (`notebooks/voice.ipynb`) | ₹0 on personal Colab/Kaggle T4 (never work laptop) |
| Voice (Dev Fallback) | `edge-tts` (`hi-IN-MadhurNeural`) | ₹0 local CLI |
| Scene Visuals | `gemini-2.5-flash-image` + Pillow cards | ₹0 free tier / local fallback |
| AI Animation | `notebooks/animate.ipynb` (Wan2.1-1.3B / LTX-Video 2B / AnimateDiff) | ₹0 on personal Colab/Kaggle T4 (never work laptop) |
| Charts | `matplotlib` animated 1080×1920 MP4 | ₹0 local |
| Assembly & Mixing | Pure FFmpeg + ffprobe | ₹0 local, `<200 MB RAM` |
| Newsletter Host | GitHub Pages via `.github/workflows/pages.yml` (`site/`) | ₹0 public repo |
| Video Publishing | YouTube Data API v3 + Meta Instagram Graph API | ₹0 (YT private until audit; IG Creator/Business + FB Page) |
