"""Unified CLI entry point for Margin Notes with --dry-run & friendly errors (Steps 1.62-1.63)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

import requests

from marginnotes import jobs
from marginnotes.animate import animate_scenes
from marginnotes.audio import generate_audio
from marginnotes.colab_sync import push_job_for_colab
from marginnotes.captions import generate_captions
from marginnotes.cleanup import prune_all_jobs, prune_job_storage
from marginnotes.config import get_env, load_config, resolve_repo_path
from marginnotes.cover import generate_covers
from marginnotes.docs_sync import (
    authorize_drive_oauth,
    push_newsletter_doc,
    push_short_doc,
    sync_job_docs_from_drive,
)
from marginnotes.draft_newsletter import draft_newsletter
from marginnotes.draft_short import draft_short
from marginnotes.factcheck import run_factcheck
from marginnotes.llm import MissingAPIKeyError
from marginnotes.poller import poll_selected_topics
from marginnotes.preview import build_preview_html
from marginnotes.publish import ApprovalGateError, publish_job
from marginnotes.qa import run_qa
from marginnotes.render import render_short
from marginnotes.research import run_research
from marginnotes.revise import process_sheet_revisions, run_revision
from marginnotes.sheets import ControlPanelClient
from marginnotes.suggest_topics import suggest_and_push
from marginnotes.topic_memory import sync_and_prune_sheet
from marginnotes.visuals import build_job_visuals


def _print_friendly_error(exc: Exception) -> int:
    if isinstance(exc, MissingAPIKeyError):
        print(f"[Config Error] {exc}", file=sys.stderr)
        print("Fix: Open .env and set GEMINI_API_KEY=<your-google-ai-studio-key>.", file=sys.stderr)
        return 2
    if isinstance(exc, ApprovalGateError):
        print(f"[Gate Blocked] {exc}", file=sys.stderr)
        return 3
    if isinstance(exc, FileNotFoundError):
        print(f"[Missing File] {exc}", file=sys.stderr)
        return 2
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        print("[Network Error] Could not reach remote API. Check your internet/Wi-Fi connection and retry.", file=sys.stderr)
        return 4
    if isinstance(exc, ValueError) and "GOOGLE_SHEET_ID" in str(exc):
        print("[Config Error] GOOGLE_SHEET_ID is empty in .env.", file=sys.stderr)
        print("Fix: Copy your Control Panel Google Sheet ID into .env as GOOGLE_SHEET_ID=...", file=sys.stderr)
        return 2
    print(f"[Error] {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1


def _validate_env_dry_run() -> dict[str, object]:
    cfg = load_config()
    sa_path = resolve_repo_path(get_env("GOOGLE_SA_JSON_PATH", "secrets/sa.json"))
    yt_path = resolve_repo_path(get_env("YT_CLIENT_JSON_PATH", "secrets/yt_client.json"))
    return {
        "dry_run": True,
        "project": cfg.get("project", {}).get("name", "Margin Notes"),
        "gemini_model": cfg.get("gemini", {}).get("fast_model"),
        "gemini_key_set": bool(get_env("GEMINI_API_KEY")),
        "sheet_id_set": bool(get_env("GOOGLE_SHEET_ID")),
        "sa_json_exists": sa_path.exists(),
        "yt_client_exists": yt_path.exists(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marginnotes",
        description="Margin Notes — Dual-output English newsletter + 60-90s YouTube Shorts pipeline",
    )
    parser.add_argument("--version", action="version", version="marginnotes 0.1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run full two-gate orchestration cycle")
    p_run.add_argument("--dry-run", action="store_true", help="Validate config & print planned stages without API writes")

    p_sug = sub.add_parser("suggest", help="Fetch India RSS feeds and suggest diverse multi-domain topics")
    p_sug.add_argument("--count", type=int, default=None, help="Number of topics to suggest (default from config.yaml: 12)")
    p_sug.add_argument("--focus", default="", help="Optional theme/domain focus (leave blank for broad cross-domain mix)")
    p_sug.add_argument("--dry-run", action="store_true")

    p_poll = sub.add_parser("poll", help="Pick up Selected rows from Google Sheets")
    p_poll.add_argument("--dry-run", action="store_true")

    p_clean = sub.add_parser("cleanup", help="Archive and remove discarded/unpicked topics from the Control Panel Sheet")
    p_clean.add_argument("--dry-run", action="store_true")

    p_res = sub.add_parser("research", help="Collect sources and extract facts for a job")
    p_res.add_argument("--job", required=True)

    p_draft = sub.add_parser("draft", help="Draft newsletter, Short script, and fact-check report")
    p_draft.add_argument("--job", required=True)

    p_rev = sub.add_parser("revise", help="Run Gate 1/2 revision loop from Sheet or explicit feedback")
    p_rev.add_argument("--job", default="")
    p_rev.add_argument("--feedback", default="")
    p_rev.add_argument("--newsletter-only", action="store_true")
    p_rev.add_argument("--short-only", action="store_true")

    sub.add_parser("auth-drive", help="One-time Google Drive OAuth login to enable live Google Docs sync")

    p_push = sub.add_parser("push-docs", help="Push newsletter (article.md) and Short script (short.json) to Google Drive as editable Google Docs")
    p_push.add_argument("--job", required=True)

    p_pull = sub.add_parser("pull-docs", help="Pull live edits from Google Docs back into local article.md & short.json and finalize versions")
    p_pull.add_argument("--job", required=True)

    p_prune = sub.add_parser("prune", help="Clean superseded local & Google Drive draft versions to keep storage small")
    p_prune.add_argument("--job", default="", help="Specific job ID to prune")
    p_prune.add_argument("--all", action="store_true", dest="prune_all", help="Prune all jobs in jobs/")
    p_prune.add_argument("--keep", type=int, default=None, help="Override number of archived versions to keep")
    p_prune.add_argument("--include-media", action="store_true", help="Also clean temporary render frames/intermediates after short.mp4 exists")

    p_colab = sub.add_parser("colab-prep", help="Build keyframes and sync short.json + keyframes to Google Drive for Colab T4")
    p_colab.add_argument("--job", required=True)

    p_media = sub.add_parser("media", help="Generate voiceover, captions, visuals, animation, cover, and preview")
    p_media.add_argument("--job", required=True)
    p_media.add_argument("--use-external-audio", type=Path, default=None)
    p_media.add_argument("--use-colab-clips", type=Path, default=None)
    p_media.add_argument("--anim-provider", default=None)

    p_ren = sub.add_parser("render", help="Render 1080x1920 short.mp4 via pure FFmpeg")
    p_ren.add_argument("--job", required=True)

    p_qa = sub.add_parser("qa", help="Run automated QA checks on rendered Short")
    p_qa.add_argument("--job", required=True)

    p_pub = sub.add_parser("publish", help="Publish Gate-2-approved outputs (Pages, YouTube, Email)")
    p_pub.add_argument("--job", default="")
    p_pub.add_argument("--latest", action="store_true")
    p_pub.add_argument("--dry-run", action="store_true")

    p_app = sub.add_parser("app", help="Launch local Desktop Web App")
    p_app.add_argument("--host", default="127.0.0.1")
    p_app.add_argument("--port", type=int, default=8765)
    p_app.add_argument("--no-browser", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "run":
            if args.dry_run:
                summary = _validate_env_dry_run()
                print(json.dumps(summary, indent=2))
                return 0
            picked = poll_selected_topics()
            for item in picked:
                jid = item["job_id"]
                run_research(jid)
                draft_newsletter(jid)
                draft_short(jid)
                run_factcheck(jid)
            process_sheet_revisions()
            print(f"Cycle complete. Picked {len(picked)} selected topic(s).")
            return 0

        if args.command == "suggest":
            added = suggest_and_push(count=args.count, focus=args.focus, dry_run=args.dry_run)
            print(json.dumps(added, indent=2))
            return 0

        if args.command == "poll":
            picked = poll_selected_topics(dry_run=args.dry_run)
            print(json.dumps(picked, indent=2))
            return 0

        if args.command == "cleanup":
            summary = sync_and_prune_sheet(ControlPanelClient(), dry_run=args.dry_run)
            print(json.dumps(summary, indent=2))
            return 0

        if args.command == "research":
            brief = run_research(args.job)
            print(f"Saved sources.json for {args.job} ({len(brief.get('key_facts', []))} facts).")
            return 0

        if args.command == "draft":
            nl = draft_newsletter(args.job)
            sh = draft_short(args.job)
            fc = run_factcheck(args.job)
            print(f"Drafted {args.job}: {nl.word_count}w newsletter, {sh.estimated_total_sec}s Short, {fc.flagged_count} fact-check flag(s).")
            return 0

        if args.command == "revise":
            if args.job:
                rev_nl = not args.short_only
                rev_sh = not args.newsletter_only
                res = run_revision(args.job, args.feedback, revise_newsletter=rev_nl, revise_short=rev_sh)
                print(json.dumps(res, indent=2))
            else:
                res = process_sheet_revisions()
                print(json.dumps(res, indent=2))
            return 0

        if args.command == "auth-drive":
            token_path = authorize_drive_oauth()
            print(f"Google Drive OAuth authorized! Token saved to {token_path}")
            return 0

        if args.command == "push-docs":
            out: dict[str, object] = {"job_id": args.job}
            job_dir = jobs.get_job_dir(args.job)
            if (job_dir / "article.md").exists():
                out["newsletter"] = push_newsletter_doc(args.job)
            if (job_dir / "short.json").exists():
                out["short"] = push_short_doc(args.job)
            print(json.dumps(out, indent=2))
            return 0

        if args.command == "pull-docs":
            res = sync_job_docs_from_drive(args.job)
            print(json.dumps(res, indent=2))
            return 0

        if args.command == "prune":
            if args.prune_all or not args.job:
                res = prune_all_jobs(
                    keep_local=args.keep,
                    keep_drive=args.keep,
                    include_intermediate_media=args.include_media,
                )
            else:
                res = prune_job_storage(
                    args.job,
                    keep_local=args.keep,
                    keep_drive=args.keep,
                    include_intermediate_media=args.include_media,
                )
            print(json.dumps(res, indent=2))
            return 0

        if args.command == "colab-prep":
            build_job_visuals(args.job)
            synced = push_job_for_colab(args.job)
            print(json.dumps(synced, indent=2))
            return 0

        if args.command == "media":
            generate_audio(args.job, use_external_audio=args.use_external_audio)
            generate_captions(args.job)
            build_job_visuals(args.job)
            animate_scenes(args.job, provider=args.anim_provider, use_colab_clips=args.use_colab_clips)
            generate_covers(args.job)
            build_preview_html(args.job)
            print(f"Media assets & preview.html ready for {args.job}.")
            return 0

        if args.command == "render":
            out = render_short(args.job)
            print(f"Rendered {out}")
            return 0

        if args.command == "qa":
            report = run_qa(args.job)
            print(json.dumps(report, indent=2))
            return 0 if report["passed"] else 1

        if args.command == "publish":
            job_id = args.job
            if not job_id and args.latest:
                candidates = sorted(p.name for p in jobs.DEFAULT_JOBS_ROOT.iterdir() if p.is_dir()) if jobs.DEFAULT_JOBS_ROOT.exists() else []
                if not candidates:
                    raise FileNotFoundError("No jobs found in jobs/. Select a topic and run drafting first.")
                job_id = candidates[-1]
            if not job_id:
                raise ValueError("Provide --job <ID> or --latest.")
            res = publish_job(job_id, dry_run=args.dry_run)
            print(json.dumps(res, indent=2))
            return 0

        if args.command == "app":
            from marginnotes.app import run_desktop_app

            run_desktop_app(host=args.host, port=args.port, open_browser=not args.no_browser)
            return 0

        return 0
    except Exception as exc:
        return _print_friendly_error(exc)


if __name__ == "__main__":
    sys.exit(main())
