# Margin Notes — Project Brief

## 1. Final Form
- **Dual Output on One Topic:** A **60–90 second vertical (9:16, 1080×1920) Hinglish Short** condensed from an **800–1,200 word English newsletter** on the exact same topic.
- **Control Panel (Google Sheet):** Three tabs (`Topics`, `Drafts`, `Log`):
  1. AI suggests topics (`Suggested`)
  2. You pick one (`Selected`) or add your own
  3. AI drafts both outputs (`Drafted`) — pause here so you can edit locally or leave `Feedback` + check `Revise`
  4. Once approved (`Approved`), pipeline produces media and publishes automatically
- **Publishing:**
  - English newsletter auto-publishes to **GitHub Pages** (via `.github/workflows/pages.yml` deploying `site/`), then rebuilds once Short/Reel URLs return so the article links both companions.
  - Hinglish Short renders via **pure FFmpeg** (<200 MB RAM on 8 GB MacBook Air) and uploads to **YouTube Shorts** and **Instagram Reels**.
- **Shorts Production:**
  - Cloned voice via **Chatterbox TTS** on personal Google Colab T4 (`edge-tts` fast local dev fallback)
  - AI animation clips via **Colab T4** (`LTX-Video` / `Wan2.1-1.3B` / `AnimateDiff`) + scene visuals (`gemini-2.5-flash-image` / Pillow fallback)
  - Animated vertical charts (`matplotlib` 1080×1920 MP4)
  - Burned-in Hinglish captions + headline badges
  - Royalty-free music (`-20 dB`) + CC0 sound effects (`-14 dB`), normalized to `-14 LUFS`

## 2. Editorial Rules
- **Theory lens & steelmanning:** Anchor commentary in clear frameworks and steelman competing views.
- **Epistemic honesty:** Distinguish verified facts, reported estimates, and open hypotheses; include inline citations.
- **Freedom Filter:** Avoid dogmatic, sensationalist, or unverified claims; preserve nuance.
- **Runtime:** Shorts strictly target **60–90 seconds** (QA enforces `55–90s`).
- **Language:** Newsletter in **English**; Shorts narration & captions in **Hinglish**.

## 3. Platform Watch-Outs
1. **YouTube API uploads stay private** (`privacyStatus="private"`) until your Google Cloud API project passes YouTube's audit.
2. **Instagram Reels auto-posting** requires a **Creator or Business account** linked to a **Facebook Page** (and temporary public GitHub Release asset staging for media ingestion).
3. **Music, SFX & AI Disclosure:** Only use allowlisted royalty-free music and CC0 SFX logged in `docs/POLICY_AND_RIGHTS.md`. Set YouTube `status.containsSyntheticMedia = True` and tick AI disclosure toggles when visuals/animation look realistic.
4. **Heavy GPU Compute:** Always run Chatterbox TTS voice cloning, AI animation, and FLUX/SDXL on **Google Colab or Kaggle under a personal Google account** — **never** on a work laptop.
