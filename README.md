# Margin Notes

**Margin Notes** is an AI-assisted, human-in-the-loop publishing pipeline that turns one researched Indian news, society, economics, or policy story into two synchronized English outputs:
1. A **1,000–1,500 word English newsletter** following a structured 5-part editorial arc (Indian event & thesis → analysis & steelmanning → philosophical, psychological & sociological origins → parallel example from elsewhere → constructive suggestions for improvement), with attributed photos and conceptual diagrams — auto-published to **GitHub Pages** (with RSS) and optionally emailed to saved subscribers.
2. A **60–90 second vertical (9:16, 1080×1920) English YouTube Short** condensed from that exact same essay, rendered with **pure FFmpeg (<200 MB RAM)**, synced English captions, `-14 LUFS` loudness mastering, **Chatterbox TTS cloned voiceover** (`edge-tts` local fallback), and **SVD-XT fp16 Image-to-Video AI animation** offloaded to a free Colab/Kaggle T4 GPU.

> **Live Newsletter:** https://prasiddhanarayan.github.io/margin-notes/  
> **Live Edition #1 (`MN-011`):** [The Architecture of Public Distrust](https://prasiddhanarayan.github.io/margin-notes/issues/mn-011-the-architecture-of-public-distrust/index.html) · [Companion YouTube Short](https://youtube.com/shorts/wVYOrN8cRdQ) *(private until channel audit)*  
> **RSS Feed:** https://prasiddhanarayan.github.io/margin-notes/feed.xml  
> **Demo Video:** _Coming next (script ready in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md))_

---

## Screenshots

| Live Newsletter Archive (GitHub Pages) | Published Issue #1 (`MN-011`) |
| :---: | :---: |
| ![Margin Notes Live Newsletter Home](docs/images/newsletter_home.png) | ![Margin Notes Issue MN-011](docs/images/newsletter_issue.png) |

---

## How It Works (Plain English)

1. **Discover across 21 live Indian feeds:** Margin Notes concurrently pulls 21 Indian RSS feeds spanning politics, economics, society, education, cities, law, environment, startups, culture, and sports (*The Hindu*, *Indian Express*, *Livemint*, *Economic Times*, *Finshots*, *The Ken*, *Inc42*, *Bar & Bench*, *Mongabay India*). Gemini pitches **12+ diverse topics** into your **Google Sheet Control Panel** (or you add your own topic in the local **Desktop Web App**).
2. **Collect grounded evidence first:** Once you mark a topic `Selected`, `research.py` fetches primary article text plus Wikipedia background (including a verified Wikipedia lookup for the global/historical parallel) into `sources.json` so every claim and number is bound to a real URL.
3. **Draft & edit collaboratively (Gate 1):** Gemini drafts the magazine-grade English newsletter (`article.md`), condenses it into a strict 60–90s YouTube Short (`short.json`), runs a claim-by-claim fact-check (`factcheck_report.md`), and pushes both drafts to **Google Docs** for two-way live editing (`push-docs` / `pull-docs`). Independent **Revise Newsletter** and **Revise Short** checkboxes let you iterate freely before giving the Gate 1 go-ahead.
4. **Offload heavy GPU work to free Colab/Kaggle T4:** Running `marginnotes colab-prep --job <ID>` syncs `short.json` and keyframes to Google Drive. Our unified [colab_gpu_worker.ipynb](notebooks/colab_gpu_worker.ipynb) (auto-detecting Colab T4 & Kaggle T4, pinning CUDA PyTorch) generates **Chatterbox TTS** cloned voice WAVs and **SVD-XT fp16** (4.20 GB, ungated) 9:16 AI-animated video clips — with smart resume.
5. **Pure-FFmpeg assembly, QA & Gate 2 Preview:** Back on an 8 GB MacBook Air, `marginnotes media` pulls the Colab voice & animated clips from Drive, generates attributed Wikimedia Commons visuals + conceptual diagrams (`rights_log.json`), renders `short.mp4` via pure FFmpeg (`<200 MB RAM`), runs 7 automated QA checks (`1080×1920`, `55–90s`, `-14 LUFS`, captions, rights, `containsSyntheticMedia`), and builds a single-page HTML Contact Sheet (`preview.html`).
6. **Publish with one click:** Once you tick **Approve Newsletter** and/or **Approve Short**, `marginnotes publish` deploys GitHub Pages, uploads the Short privately to YouTube (`containsSyntheticMedia=True`), rebuilds the essay cross-linking the live Short URL, optionally emails saved subscribers, and updates the Control Panel Sheet.

---

## Architecture

```mermaid
flowchart LR
    UI["Desktop Web App (app.py)<br/>Topics · Feedback · Gates · Subscribers"] <--> A["Google Sheet Control Panel<br/>(Topics · Drafts · Log · Subscribers)"]
    A --> B["suggest_topics.py (21 India Feeds)<br/>poller.py + topic_memory.py"]
    B --> C["research.py<br/>(sources.json + parallel Wikipedia)"]
    C --> D["draft_newsletter.py & draft_short.py<br/>+ docs_sync.py (2-Way Google Docs)"]
    D --> E["factcheck.py<br/>(GATE 1 Pause: Drafted)"]
    E -->|Revise Newsletter / Short| F["revise.py"]
    F --> E
    E -->|Gate 1: Draft Approved| G["colab_sync.py -> Colab/Kaggle T4<br/>Chatterbox Voice + SVD-XT fp16 I2V"]
    G --> H["audio.py · captions.py · visuals.py<br/>animate.py · cover.py"]
    H --> I["render.py (Pure FFmpeg <200 MB RAM)<br/>1080x1920 · -14 LUFS · EN Captions"]
    I --> J["qa.py (7 Checks) & preview.html<br/>(GATE 2 Pause: Media Ready)"]
    J -->|Approve Newsletter / Short| K["site_builder.py (GitHub Pages + RSS)<br/>publish_youtube.py (Private Default)<br/>email_newsletter.py (Optional SMTP/Resend)"]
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
Place your Google Service Account JSON in `secrets/sa.json` and Desktop App OAuth client JSON in `secrets/yt_client.json` (both gitignored).

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yes | Google AI Studio key for topic ideation, research, drafting, and fact-checking |
| `GOOGLE_SHEET_ID` | Yes | ID of your `Margin Notes Control Panel` Google Sheet (`Topics`, `Drafts`, `Log`, `Subscribers`) |
| `GOOGLE_SA_JSON_PATH` | Yes | Path to Service Account JSON (default `secrets/sa.json`) |
| `YT_CLIENT_JSON_PATH` | For YT/Drive | Desktop OAuth2 client JSON (default `secrets/yt_client.json`) |
| `YT_TOKEN_JSON_PATH` | Auto-created | Cached YouTube OAuth2 token (default `secrets/yt_token.json`) |
| `SITE_BASE_URL` | Yes | Live GitHub Pages URL (`https://prasiddhanarayan.github.io/margin-notes`) |
| `SMTP_USER` / `SMTP_APP_PASSWORD` | Optional | Gmail App Password for emailing saved subscribers |
| `RESEND_API_KEY` | Optional | Alternative free-tier email delivery API (takes priority over SMTP if set) |
| `FAL_KEY` / `REPLICATE_API_TOKEN` | Optional | Paid cloud I2V fallback within `≤ ₹100/video` cap (default is ₹0 Colab/Kaggle T4) |

### 4. Verify & Run
```bash
# 1. Verify Gemini, Google Sheets, and YouTube client JSON
.venv/bin/python scripts/test_connections.py

# 2. One-time Google Drive OAuth (enables live Google Docs sync + Colab Drive sync)
.venv/bin/marginnotes auth-drive

# 3. Dry-run CLI validation (zero API writes)
.venv/bin/marginnotes run --dry-run

# 4. Launch the local Desktop Web App (or double-click "Margin Notes.command" on Desktop)
.venv/bin/marginnotes app

# 5. Run automated test suite (26/26 passing) & secret scan (0 leaks)
.venv/bin/pytest -v
gitleaks detect --source . -v
```

---

## Limitations & Watch-Outs
- **YouTube Privacy Default:** Unaudited Google Cloud API projects upload videos as **`private`** automatically (`privacyStatus="private"`). Review and flip to **Public** manually in YouTube Studio.
- **AI Disclosure:** `rights_log.json` automatically sets `containsSyntheticMedia = True` on YouTube uploads whenever AI visuals, animation, or voice cloning are used.
- **GPU Isolation:** Heavy GPU workloads ([colab_gpu_worker.ipynb](notebooks/colab_gpu_worker.ipynb) — Chatterbox TTS voice cloning + SVD-XT fp16 animation) run on personal Google Colab/Kaggle T4 GPUs — never locally on an 8 GB MacBook Air.

## License & Credits
Released under the [MIT License](LICENSE). See [CREDITS.md](CREDITS.md) for all models, libraries, and APIs used.
