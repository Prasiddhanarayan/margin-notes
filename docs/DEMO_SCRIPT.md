# Margin Notes — 2.5-Minute Demo Video Script (Step 1.79)

**Target Runtime:** 2:15 – 2:35 (1080p screen capture + crisp voiceover)

---

### 0:00 – 0:20 | Hook (Show the Finished Dual Output First)
- **Visual:** Side-by-side split screen: live **Margin Notes GitHub Pages newsletter** (scrolling past an embedded chart and diagram) on the left + playing **60–90s vertical English YouTube Short** (with animated chart, AI motion, and crisp captions) on the right.
- **Voiceover:** *"One researched idea, two completely different formats: a 1,200-word essay emailed straight to subscribers, and a 75-second YouTube Short in my own voice — both built from the exact same evidence pack, with zero hallucinated stats and full human approval before anything goes live."*

### 0:20 – 0:45 | The Problem
- **Visual:** Quick cutaway to messy browser tabs + a 3-bullet slide showing the usual failure modes of "AI content factories" (hallucinated numbers, bloated cloud costs, no editorial control).
- **Voiceover:** *"Most AI content tools fail in two ways: they invent statistics from memory, or they publish generic slop without giving the author real control. Margin Notes solves both with a two-gate human-in-the-loop architecture that runs on an 8 GB MacBook Air for near-zero cost."*

### 0:45 – 1:35 | Live Demo (Desktop Web App + Google Sheet)
- **Visual:** Open the local **Margin Notes Desktop Web App** (`Margin Notes.command`) beside the **Google Sheet Control Panel**.
  1. Show 5 theory-lens topics suggested from live RSS feeds.
  2. Click a topic → show `sources.json` (real URLs), `article.md`, `short.json`, and `factcheck_report.md`.
  3. Type a feedback note and click **Revise Short Only** (showing independent Newsletter vs Short checkboxes).
  4. Click **Gate 1: Approve Drafts** → show `preview.html` (rich newsletter + storyboard + playable `short.mp4` + `qa_report.json` + `rights_log.json`).
  5. Show the **Subscribers** panel and tick **Approve Newsletter** + **Approve Short** → run `marginnotes publish --dry-run` (or live publish).
- **Voiceover:** *"Everything flows through a local FastAPI desktop app synced to Google Sheets. Gate 1 lets me revise the newsletter and Short independently until the arguments and fact-checks are airtight. Only then does Gate 2 spend compute on voice, animated charts, cloud AI motion, and pure-FFmpeg assembly — and nothing publishes until I explicitly tick Approve."*

### 1:35 – 2:05 | Under the Hood (Architecture & Engineering Craft)
- **Visual:** Scroll over the Mermaid diagram in `README.md`, flash `jobs.py` (SHA-256 stage caching), `render.py` (pure FFmpeg `<200 MB RAM`), and green `pytest` + `gitleaks` output in terminal.
- **Voiceover:** *"Under the hood, every stage hashes its inputs inside `job.json` so re-runs skip finished work automatically. Heavy GPU steps like Chatterbox voice cloning and LTX/Wan AI animation offload to Colab or ≤ ₹100/video cloud APIs, while local rendering uses pure FFmpeg under 200 MB of RAM. Automated QA checks duration, -14 LUFS loudness, captions, and YouTube's synthetic media disclosure flag."*

### 2:05 – 2:30 | Proof & What's Next
- **Visual:** Show live GitHub Pages archive with published issues, RSS feed, and the GitHub repo README.
- **Voiceover:** *"The full codebase is open source on GitHub, tested end-to-end, and scanned with gitleaks. Next up: adding scheduled weekly digests and A/B hook testing. Links to the repo and live Margin Notes newsletter are right below."*
