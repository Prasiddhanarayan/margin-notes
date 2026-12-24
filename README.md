# Margin Notes

**Margin Notes** is an AI-assisted, human-in-the-loop publishing pipeline that turns one researched topic into two synchronized English outputs:
1. A **1,000–1,500 word English newsletter** with embedded charts, AI illustrations, diagrams, and attributed photos — auto-published to **GitHub Pages** (with RSS) and emailed to saved subscribers.
2. A **60–90 second vertical (9:16, 1080×1920) English YouTube Short** condensed from that exact same essay, rendered with **pure FFmpeg (<200 MB RAM)**, synced English captions, royalty-free music & SFX (`-14 LUFS`), cloned voiceover (Colab Chatterbox / local `edge-tts` fallback), and cloud AI Image-to-Video animation.

> **Demo Video & GIF:** _(Add Unlisted YouTube Demo link and `docs/images/demo.gif` in Steps 1.83–1.84)_
> **Live Newsletter:** `https://prasiddhanarayan.github.io/margin-notes/` _(live once repo is flipped Public in Step 1.65)_

---

## How It Works (Plain English)

1. **Discover or enter an India-focused topic:** Every morning, Margin Notes pulls Indian news, opinion, policy, and economics RSS feeds (The Hindu, Indian Express, Livemint, Economic Times) and asks Gemini to pitch 5 sharp angles rooted in Indian society, economics, or politics — tracing each to its philosophical, psychological, and sociological origins, a global/historical parallel, and concrete suggestions for improvement (or you type your own idea in the local **Desktop Web App**).
2. **Collect real evidence first:** Once you mark a topic `Selected`, the pipeline fetches the original source articles and Wikipedia background summaries, extracting atomic facts bound to exact URLs (`sources.json`) so the AI never hallucinates numbers.
3. **Draft both formats from one truth:** Gemini writes the 1,000–1,500 word English newsletter (`article.md`) with visual slots, condenses it into a strict 60–90s YouTube Short script (`short.json`), and runs an automated claim-by-claim fact-check (`factcheck_report.md`).
4. **Gate 1 — Review & iterate freely:** You inspect both drafts in the Desktop Web App or Google Sheet, leave feedback, and trigger **Revise Newsletter** and/or **Revise Short** independently until you give the **Gate 1 Go-Ahead (`Draft Approved`)**.
5. **Produce visuals, voice & pure-FFmpeg video:** Only after Gate 1 passes does Margin Notes synthesize voiceover (cloned English voice on free Colab T4 or fast local `edge-tts`), generate static/animated `matplotlib` charts, AI illustrations/animations (`≤ ₹100/video` cloud I2V or free Colab T4), synced English captions, and stitch everything via pure FFmpeg into `short.mp4`.
6. **Gate 2 — Preview, QA & publish:** Automated QA checks resolution (`1080×1920`), duration (`55–90s`), `-14 LUFS` loudness, captions, music allowlist, and AI disclosure. Once you tick **Approve Newsletter** and/or **Approve Short**, Margin Notes deploys GitHub Pages, uploads the Short privately to YouTube (`containsSyntheticMedia=True`), cross-links the Short back onto the newsletter, and emails all saved subscribers.

---

## Architecture

```mermaid
flowchart LR
    UI["Desktop Web App (app.py)<br/>Topics · Feedback · Gates · Subscribers"] <--> A["Google Sheet Control Panel<br/>(Topics · Drafts · Log · Subscribers)"]
    A --> B["suggest_topics.py / poller.py"]
    B --> C["research.py<br/>(sources.json + citations)"]
    C --> D["draft_newsletter.py<br/>(1,000-1,500w English + visual slots)"]
    D --> E["draft_short.py<br/>(60-90s English ShortScript JSON)"]
    E --> F["factcheck.py<br/>(GATE 1 Pause: Drafted)"]
    F -->|Revise Newsletter / Short| G["revise.py"]
    G --> F
    F -->|Gate 1: Draft Approved| H["audio.py + captions.py + charts.py<br/>visuals.py + animate.py/.ipynb"]
    H --> I["render.py (Pure FFmpeg / Colab fallback)<br/>1080x1920 + Music + SFX + EN Captions"]
    I --> J["qa.py (55-90s, -14 LUFS, Rights)<br/>& preview.py (GATE 2 Pause)"]
    J -->|Media Feedback| H
    J -->|Approve Newsletter / Short| K["site_builder.py (GitHub Pages)<br/>publish_youtube.py (Private Default)<br/>email_newsletter.py (Subscribers)"]
    K --> L["Cross-link Short on Site<br/>Update Sheet Log & Status=Published"]
```

---

## Quick Start

### 1. Prerequisites
- Python 3.11+
- `ffmpeg` and `ffprobe` (`brew install ffmpeg` on macOS)

### 2. Install
```bash
git clone https://github.com/Prasiddhanarayan/margin-notes.git
cd margin-notes
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .
cp .env.example .env
```

### 3. Configure `.env` & `secrets/`
Place your Google Service Account JSON in `secrets/sa.json` and your Desktop App YouTube OAuth client JSON in `secrets/yt_client.json` (both gitignored).

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yes | Google AI Studio key for topic ideation, research, drafting, fact-checking, and AI images |
| `GOOGLE_SHEET_ID` | Yes | ID of your `Margin Notes Control Panel` Google Sheet (`Topics`, `Drafts`, `Log`, `Subscribers`) |
| `GOOGLE_SA_JSON_PATH` | Yes | Path to Service Account JSON (default `secrets/sa.json`) |
| `YT_CLIENT_JSON_PATH` | For YT upload | Desktop OAuth2 client JSON (default `secrets/yt_client.json`) |
| `YT_TOKEN_JSON_PATH` | Auto-created | Cached YouTube OAuth2 token (default `secrets/yt_token.json`) |
| `SITE_BASE_URL` | Yes | Live GitHub Pages URL (e.g. `https://<user>.github.io/margin-notes`) |
| `SMTP_USER` / `SMTP_APP_PASSWORD` | Optional | Gmail App Password for emailing saved subscribers |
| `RESEND_API_KEY` | Optional | Alternative free-tier email delivery API (takes priority over SMTP if set) |
| `FAL_KEY` / `REPLICATE_API_TOKEN` | Optional | Paid cloud I2V animation within `≤ ₹100/video` cap (default is ₹0 Colab T4) |

### 4. Verify & Run
```bash
# 1. Verify Gemini, Google Sheets, and YouTube client JSON
.venv/bin/python scripts/test_connections.py

# 2. Dry-run CLI validation (zero API writes)
.venv/bin/marginnotes run --dry-run

# 3. Launch the local Desktop Web App (or double-click "Margin Notes.command" on Mac)
.venv/bin/marginnotes app

# 4. Run full automated test suite
.venv/bin/pytest -v
```

---

## Limitations & Watch-Outs
- **YouTube Privacy Default:** Unaudited Google Cloud API projects upload videos as **`private`** automatically (`privacyStatus="private"`). Review and flip to **Public** manually in YouTube Studio (or submit Google's compliance audit form later if full hands-off public upload is desired).
- **AI Disclosure:** `rights_log.json` automatically sets `containsSyntheticMedia = True` on YouTube uploads whenever AI visuals, animation, or voice cloning are used.
- **GPU Isolation:** Heavy GPU workloads (`notebooks/voice.ipynb` Chatterbox TTS cloning and `notebooks/animate.ipynb` LTX-Video/Wan2.1) run on personal Google Colab/Kaggle T4 GPUs — never locally on an 8 GB MacBook Air.
- **Music & SFX:** Only allowlisted royalty-free music (`assets/music/`) and CC0 SFX (`assets/sfx/`) registered in [docs/POLICY_AND_RIGHTS.md](docs/POLICY_AND_RIGHTS.md) pass QA.

## License & Credits
Released under the [MIT License](LICENSE). See [CREDITS.md](CREDITS.md) for all models, libraries, and APIs used.
