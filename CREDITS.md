# Credits & Third-Party Licenses

Margin Notes builds on the following open-source libraries, AI models, and services:

## AI Models & APIs
| Component | Provider / Project | License / Terms |
| :--- | :--- | :--- |
| LLM Ideation, Research, Drafting & Fact-Check | Google Gemini API (`gemini-3.5-flash-lite`) | Google AI Studio / Gemini API Terms |
| AI Illustrations | Google Gemini Native Image (`gemini-2.5-flash-image`) | Google AI Studio / Gemini API Terms |
| Voice Cloning (Primary, Colab T4) | Resemble AI Chatterbox TTS | MIT License |
| Voiceover (Local Dev Fallback) | `edge-tts` (Microsoft Edge Read Aloud) | GPL-3.0 (wrapper) |
| Cloud AI Animation (Free Colab) | Lightricks LTX-Video 2B / Alibaba Wan2.1 | Apache-2.0 / Open-Weights |
| Cloud AI Animation (Optional Paid I2V) | fal.ai / Replicate / Veo Fast (`≤ ₹100/video`) | Provider API Terms |
| Control Panel & Publishing | Google Sheets API, YouTube Data API v3, GitHub Pages | Google / GitHub Terms |
| Email Delivery | Gmail SMTP / Resend | Provider Terms |

## Core Python Libraries & CLI Tools
| Tool / Library | Purpose | License |
| :--- | :--- | :--- |
| `FFmpeg` / `ffprobe` | Pure video assembly, Ken Burns zoom, audio loudnorm (`-14 LUFS`), subtitle burn-in | LGPL / GPL |
| `FastAPI` + `uvicorn` | Local Desktop Web App control interface | MIT / BSD-3-Clause |
| `pydantic` | Strict data schemas for scripts, briefs, and fact-check reports | MIT |
| `gspread` + `google-auth` | Google Sheets Control Panel integration | MIT / Apache-2.0 |
| `matplotlib` + `Pillow` | Static/animated charts, editorial diagrams, cover & hero thumbnails | PSF / HPND |
| `Jinja2` + `markdown` | Static newsletter website and RSS 2.0 generation | BSD-3-Clause |
| `feedparser` + `requests` + `tenacity` | RSS ingestion, source fetching, and resilient API retries | BSD / Apache-2.0 |
| `pytest` + `httpx` | Automated test suite | MIT / BSD-3-Clause |

## Audio & Photo Assets
- Royalty-free background music (`assets/music/`) and CC0 SFX (`assets/sfx/`) are tracked individually with author and license metadata in [docs/POLICY_AND_RIGHTS.md](docs/POLICY_AND_RIGHTS.md).
- Editorial photos fetched from Wikimedia Commons carry per-asset author & Creative Commons attribution inside each job's `rights_log.json` and rendered `<figcaption>`.
