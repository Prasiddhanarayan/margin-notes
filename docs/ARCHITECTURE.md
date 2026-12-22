# Margin Notes — Architecture

## Pipeline Flow (Human-Gated Dual Output)

```mermaid
flowchart LR
    A["Google Sheet: Topics"] --> B["suggest_topics / poller"]
    B --> C["research.py<br/>(brief.json + citations)"]
    C --> D["draft_newsletter.py<br/>(800-1,200w English)"]
    D --> E["draft_short.py<br/>(60-90s Hinglish JSON)"]
    E --> F["factcheck.py & sheet_sync.py<br/>(Pause: Drafted)"]
    F -->|Feedback / Edit| G["revise.py"]
    G --> F
    F -->|Approved| H["audio.py (Colab Cloned / edge-tts)<br/>charts.py + visuals.py + animate.ipynb"]
    H --> I["render.py (Pure FFmpeg)<br/>1080x1920 + Music + SFX + Captions"]
    I --> J["qa.py (55-90s, -14 LUFS, Rights)<br/>& telemetry.py"]
    J --> K["GitHub Pages (site/)<br/>YouTube Shorts (private default)<br/>Instagram Reels (temp release)"]
    K --> L["Rebuild site/ with Short + Reel links<br/>Update Sheet Log"]
```

## Key Invariants
- **Single source of truth:** `short.json` is strictly condensed from `article.md` (same thesis, citations, and facts).
- **Human edit preservation:** `sheet_sync.py` tracks file hashes/mtimes so manual edits invalidate downstream media hashes without being overwritten.
- **8 GB Mac RAM safety:** Pure FFmpeg (`<200 MB RAM`); heavy TTS cloning and AI animation run exclusively on personal Colab/Kaggle T4 GPUs.
- **No `*.mp4` in Git:** Instagram Reels staging uses a temporary public GitHub Release asset deleted immediately after publish.
