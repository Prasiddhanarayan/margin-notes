# Margin Notes — Build Plan

1. **Initialise (Done):** Repo, `.venv`, `PROJECT_BRIEF.md`, `.gitignore`, `.env.example`, `docs/*.md`, `pyproject.toml`, `requirements.txt`, stubs.
2. **Accounts & Keys (User):** Enable Sheets/Drive/YouTube APIs; save `secrets/sa.json`; create Control Panel Sheet; Meta IG Business + FB Page token.
3. **Control Panel & Research:** `models.py`, `sheets.py`, `suggest_topics.py`, `poller.py`, `research.py`.
4. **Drafting & Revision Gate:** `prompts/editorial_prompt.txt`, `draft_newsletter.py`, `draft_short.py`, `factcheck.py`, `sheet_sync.py`, `revise.py` (pauses at `Status=Drafted`).
5. **Media Production:** `notebooks/voice.ipynb` (Colab cloned voice) + `audio.py` (`edge-tts` fallback), `captions.py`, `charts.py`, `visuals.py`, `notebooks/animate.ipynb` (Colab AI animation), `assets/music/` + `assets/sfx/`, `render.py` (pure FFmpeg), `cover.py`, `qa.py` (`55–90s`, `-14 LUFS`, rights), `telemetry.py`.
6. **Publishing & Pages:** `site_builder.py`, `.github/workflows/pages.yml` (`site/`), `publish_youtube.py` (`private` + `containsSyntheticMedia=True`), `publish_instagram.py` (temp public GitHub Release asset), `publish.py` (rebuilds newsletter with Short/Reel links).
7. **CLI & Launch:** `cli.py`, early `gitleaks` + Public repo + Pages enable, 3 real editions, README/GIF/demo, `v1.0` Release.
