# Margin Notes — Project Brief

## 1. Final Form
- **Dual Output on One Topic:** A **60–90 second vertical (9:16, 1080×1920) English Short** (in your cloned voice and tone) condensed from a **1,000–1,500 word English newsletter** on the exact same topic.
- **Desktop Web App (Primary Control Interface):** A clickable local desktop web app (`marginnotes app` / macOS launcher) backed by the Google Sheet Control Panel where you can:
  1. View AI-suggested topics (`Suggested`), pick one (`Selected`), or type in your own topic
  2. Trigger research + drafting → inspect both scripts (`Drafted`), leave feedback, and run **iteration loops** until you give the **Gate 1 go-ahead (`Draft Approved`)**
  3. Trigger media production → generate the rich newsletter (with **graphs, photos, AI images, and diagrams**) and the 9:16 English Short video (`Media Ready`)
  4. Preview the rendered Short and newsletter, leave feedback, and run **media iteration loops** until you give the **Gate 2 go-ahead (`Approved`)**
  5. Trigger publishing across all channels
  6. **Manage Newsletter Subscribers:** Add/view/remove subscriber email addresses directly in the web app (persisted in the `Subscribers` tab so every future newsletter reaches them automatically)
- **Control Panel (Google Sheet):** Four tabs (`Topics`, `Drafts`, `Log`, `Subscribers`) synced with the desktop web app. The `Topics` tab includes separate **`Revise Newsletter`**, **`Revise Short`**, **`Approve Newsletter`**, and **`Approve Short`** checkboxes so each output can be revised and approved independently.
- **Publishing:**
  - **English Newsletter:** Auto-publishes to **GitHub Pages** (via `.github/workflows/pages.yml` deploying `site/`), rebuilds once the YouTube Short URL returns so the article links its companion Short, and **automatically emails the formatted newsletter to all saved subscribers**.
  - **English Short:** Renders via **pure FFmpeg** (<200 MB RAM on 8 GB MacBook Air, with an optional Google Colab rendering notebook if compute becomes a bottleneck) and uploads to **YouTube Shorts**.
- **Rich Media & Shorts Production:**
  - **Newsletter Visuals:** Embedded `matplotlib` charts/graphs, AI-generated illustrations (`gemini-2.5-flash-image`), diagrams (Mermaid / Pillow), and properly attributed photos.
  - **Voiceover:** Cloned English voice & tone via **Chatterbox TTS** on personal Google Colab T4 (`edge-tts` English voice `en-IN-PrabhatNeural` for fast local dev fallback).
  - **High-Quality Cloud AI Animation (20–30% of video, ~15–25s):** Showcase-grade Image-to-Video (I2V) clips using cloud GPUs/APIs — free Colab T4/Kaggle (`LTX-Video 2B`, `Wan2.1-1.3B`, `CogVideoX-2B`) or paid cloud APIs within a **~₹100/video budget** (`Wan 2.1/2.2 14B`, `Kling 1.6/2.0`, `Hailuo/MiniMax`, `Seedance 1.0 Lite / LTX-13B`, `Veo 2/3 Fast` via fal.ai / Replicate / Gemini API).
  - **Data & Motion:** Animated vertical charts (`matplotlib` 1080×1920 MP4).
  - **Typography:** Burned-in English captions + headline badges.
  - **Mastering:** Royalty-free music (`-20 dB`) + CC0 sound effects (`-14 dB`), normalized to `-14 LUFS`.

## 2. Editorial Rules
- **India-focused lens & 5-part arc:** Pick up an event, news story, or trend relevant to **India** (Indian society, economics, politics, institutions, or culture); **analyse** what is happening (steelmanning competing views before critiquing); trace its **philosophical, psychological, and sociological origins**; provide a grounded **parallel example from elsewhere** (another country or historical era); and offer concrete, trade-off-aware **suggestions for improvement**.
- **Epistemic honesty:** Distinguish verified facts, reported estimates, and open hypotheses; preserve inline citations and never invent statistics or URLs.
- **Freedom Filter:** Avoid dogmatic preaching, partisan outrage, sensationalist framing, or unverified claims; preserve nuance so readers think for themselves.
- **Runtime:** Shorts strictly target **60–90 seconds** (automated QA enforces `55–90s`).
- **Language:** Both the **Newsletter (1,000–1,500 words)** and the **YouTube Short (60–90s narration & captions)** are in **English**, delivered in your personal voice and tone.

## 3. Platform Watch-Outs
1. **YouTube API uploads stay private** (`privacyStatus="private"`) until your Google Cloud API project passes YouTube's audit.
2. **Music, SFX, Photos & AI Disclosure:** Only use allowlisted royalty-free music and CC0 SFX logged in `docs/POLICY_AND_RIGHTS.md`, attribute any photos used in the newsletter, set YouTube `status.containsSyntheticMedia = True`, and tick AI disclosure toggles whenever visuals/animation look realistic.
3. **Heavy GPU Compute:** Always run Chatterbox TTS voice cloning, AI animation, FLUX/SDXL, and optional cloud FFmpeg rendering on **Google Colab, Kaggle, or cloud APIs under a personal account** — **never** on a work laptop.
