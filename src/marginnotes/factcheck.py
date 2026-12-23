"""Deterministic claim/number extractor + Gemini source verifier (Steps 1.30-1.31)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from marginnotes import jobs
from marginnotes.llm import generate_text
from marginnotes.models import FactCheckItem, FactCheckReport, ShortScript
from marginnotes.sheets import ControlPanelClient

NUMERIC_CLAIM_RE = re.compile(
    r"(?:₹|\$|€|£)?\b\d[\d,\.]*\s*(?:%|percent|billion|million|trillion|crore|lakh|x|times|bps|years?|months?)\b"
    r"|\b(?:19|20)\d{2}\b",
    re.IGNORECASE,
)


def extract_claims_deterministic(text: str) -> list[str]:
    """Extract sentences containing concrete numbers, percentages, currencies, or years."""
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    claims: list[str] = []
    seen: set[str] = set()
    for sent in sentences:
        clean = sent.strip().lstrip("#-* ")
        if len(clean) < 18:
            continue
        if NUMERIC_CLAIM_RE.search(clean) and clean not in seen:
            seen.add(clean)
            claims.append(clean)
    return claims


def extract_all_job_claims(job_dir: Path) -> list[dict[str, str]]:
    """Scan both article.md and short.json for verifiable claims."""
    results: list[dict[str, str]] = []
    article_path = job_dir / "article.md"
    short_path = job_dir / "short.json"

    if article_path.exists():
        for claim in extract_claims_deterministic(article_path.read_text(encoding="utf-8")):
            results.append({"location": "newsletter", "claim": claim})

    if short_path.exists():
        script = ShortScript.model_validate_json(short_path.read_text(encoding="utf-8"))
        for claim in extract_claims_deterministic(script.full_narration):
            results.append({"location": "short", "claim": claim})

    return results


def render_factcheck_markdown(report: FactCheckReport) -> str:
    """Format a FactCheckReport into readable factcheck_report.md."""
    lines = [
        f"# Fact-Check Report — {report.job_id}",
        "",
        f"- **Claims Checked:** {report.total_claims_checked}",
        f"- **Flagged Items:** {report.flagged_count}",
        "",
        "| Verdict | Location | Claim | Evidence Note | Source |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for item in report.items:
        claim_clean = item.claim.replace("|", "\\|")[:140]
        note_clean = item.evidence_note.replace("|", "\\|")[:140]
        src = f"[link]({item.source_url})" if item.source_url else "—"
        lines.append(f"| **{item.verdict}** | {item.location} | {claim_clean} | {note_clean} | {src} |")
    if not report.items:
        lines.append("| — | — | No numeric/date claims extracted | — | — |")
    return "\n".join(lines) + "\n"


def run_factcheck(
    job_id: str,
    *,
    jobs_root: Path | None = None,
    sheet_client: ControlPanelClient | None = None,
    sync_sheet: bool = True,
    force: bool = False,
) -> FactCheckReport:
    """Run deterministic extraction + Gemini source-verification pass against sources.json."""
    job_dir = jobs.get_job_dir(job_id, jobs_root=jobs_root)
    sources_path = job_dir / "sources.json"
    if not sources_path.exists():
        raise FileNotFoundError(f"Missing {sources_path}. Run research stage first.")

    extracted = extract_all_job_claims(job_dir)
    sources_text = sources_path.read_text(encoding="utf-8")
    payload = {
        "claims": extracted,
        "sources_hash": jobs.compute_input_hash(sources_text),
    }

    report_json_path = job_dir / "factcheck_report.json"
    if not force and report_json_path.exists() and not jobs.should_run_stage(job_id, "factcheck", payload, jobs_root=jobs_root):
        return FactCheckReport.model_validate_json(report_json_path.read_text(encoding="utf-8"))

    try:
        items: list[FactCheckItem] = []
        if extracted:
            prompt = f"""You are a strict fact-checker for Margin Notes.
Compare every extracted claim below ONLY against the evidence pack (sources.json).
Mark each claim as:
- "supported": explicitly backed by a fact/quote in sources.json
- "needs_citation": plausible/background context but missing explicit inline citation
- "unsupported": number, date, or fact NOT present in sources.json
- "contradicted": directly conflicts with sources.json

CLAIMS TO VERIFY:
{json.dumps(extracted[:40], indent=2)}

EVIDENCE PACK (sources.json):
{sources_text[:12000]}

Return ONLY a JSON array of objects with exact keys:
- "claim": string
- "location": "newsletter" | "short" | "both"
- "verdict": "supported" | "needs_citation" | "unsupported" | "contradicted"
- "evidence_note": concise 1-sentence justification
- "source_url": matching URL from sources.json or ""
"""
            res = generate_text(prompt, use_pro=False, json_mode=True)
            parsed = res.as_json()
            if isinstance(parsed, dict) and "items" in parsed:
                parsed = parsed["items"]
            items = [FactCheckItem.model_validate(obj) for obj in parsed]

        flagged = [i for i in items if i.verdict != "supported"]
        report = FactCheckReport(
            job_id=job_id,
            total_claims_checked=len(items),
            flagged_count=len(flagged),
            items=items,
        )

        report_json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        (job_dir / "factcheck_report.md").write_text(render_factcheck_markdown(report), encoding="utf-8")

        jobs.mark_stage_done(
            job_id,
            "factcheck",
            payload,
            artifacts=["factcheck_report.md", "factcheck_report.json"],
            metadata={"checked": report.total_claims_checked, "flagged": report.flagged_count},
            jobs_root=jobs_root,
        )

        if sync_sheet:
            client = sheet_client or ControlPanelClient()
            summary = (
                "0 flags — all checked claims supported"
                if report.flagged_count == 0
                else f"{report.flagged_count} flagged claim(s): " + "; ".join(f.claim[:50] for f in flagged[:3])
            )
            client.append_log(job_id, stage="factcheck", status="done", message=summary)

        return report
    except Exception as exc:
        jobs.mark_stage_failed(job_id, "factcheck", str(exc), input_payload=payload, jobs_root=jobs_root)
        raise
