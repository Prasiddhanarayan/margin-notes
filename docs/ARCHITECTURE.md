# Margin Notes — Architecture

## Pipeline Flow (Two-Gate Human-in-the-Loop + Desktop Web App)

```mermaid
flowchart LR
    UI["Desktop Web App (app.py)<br/>Topics · Feedback · Gates · Subscribers"] <--> A["Google Sheet Control Panel<br/>(Topics · Drafts · Log · Subscribers)"]
    A --> B["suggest_topics / poller"]
    B --> C["research.py<br/>(brief.json + citations)"]
    C --> D["draft_newsletter.py<br/>(1,000-1,500w English + visual slots)"]
    D --> E["draft_short.py<br/>(60-90s English JSON)"]
    E --> F["factcheck.py & sheet_sync.py<br/>(GATE 1 Pause: Drafted)"]
    F -->|Feedback / Edit Loop| G["revise.py"]
    G --> F
    F -->|Gate 1 Go-Ahead: Draft Approved| H["audio.py (Colab Cloned EN / edge-tts)<br/>charts.py + visuals.py + animate.py/.ipynb"]
    H --> I["render.py (Pure FFmpeg / optional Colab)<br/>1080x1920 + Music + SFX + EN Captions"]
    I --> J["qa.py (55-90s, -14 LUFS, Rights)<br/>& preview.py (GATE 2 Pause: Media Ready)"]
    J -->|Media Feedback Loop| H
    J -->|Gate 2 Go-Ahead: Approved| K["GitHub Pages (site/)<br/>YouTube Shorts (private default)<br/>email_newsletter.py (Subscribers)"]
    K --> L["Rebuild site/ with YouTube Short link<br/>Update Sheet Log & Status=Published"]
```

## Two-Gate State Machine & Iteration Loops
Every critical transition requires an explicit go-ahead flag (via the Desktop Web App or Google Sheet):
1. `Suggested` → `Selected` (pick an AI suggestion or type a custom topic)
2. `Selected` → `Drafted` (**Gate 1 Pause:** review `article.md` + `short.json` + `factcheck_report.md`; loop through `Feedback` + `Revise` as many times as needed)
3. `Drafted` → `Draft Approved` (**Gate 1 Go-Ahead Flag:** unlocks media generation so voice/animation budget is never spent on unapproved scripts)
4. `Draft Approved` → `Media Ready` (**Gate 2 Pause:** inspect rich newsletter HTML with graphs/photos/AI images/diagrams + rendered `short.mp4` + `qa.py` report; loop back to regenerate visuals/animation/render on feedback)
5. `Media Ready` → `Approved` (**Gate 2 Go-Ahead Flag:** unlocks publishing)
6. `Approved` → `Published` (deploys GitHub Pages, uploads YouTube Short, rebuilds article with Short link, and emails all saved subscribers)

## Key Invariants
- **Single source of truth:** `short.json` is strictly condensed from `article.md` (same thesis, citations, and facts).
- **Human edit preservation:** `sheet_sync.py` tracks file hashes/mtimes so manual edits invalidate downstream media hashes without being overwritten.
- **8 GB Mac RAM safety + Colab escape hatch:** Pure FFmpeg (`<200 MB RAM`) locally by default; heavy TTS cloning, high-quality AI animation, and optional cloud rendering (`notebooks/render_colab.ipynb`) run on personal Colab/Kaggle GPUs or cloud APIs.
- **No `*.mp4` in Git:** Rendered videos stay local in `jobs/` (gitignored) and upload directly to YouTube Shorts via the YouTube Data API.
- **Subscriber persistence:** Emails added in the Desktop Web App are saved to the `Subscribers` tab (with local cache fallback) and automatically included in every subsequent newsletter send.
