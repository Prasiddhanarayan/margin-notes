"""Local Desktop Web App for Margin Notes (FastAPI + embedded UI) (Step 1.61).

Launch via:
  .venv/bin/marginnotes app
or double-click `Margin Notes.command` on macOS.
"""

from __future__ import annotations

import json
import webbrowser
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from marginnotes import jobs
from marginnotes.animate import animate_scenes
from marginnotes.audio import generate_audio
from marginnotes.captions import generate_captions
from marginnotes.cleanup import prune_job_storage
from marginnotes.colab_sync import push_job_for_colab
from marginnotes.cover import generate_covers
from marginnotes.docs_sync import push_newsletter_doc, push_short_doc, sync_job_docs_from_drive
from marginnotes.draft_newsletter import draft_newsletter
from marginnotes.draft_short import draft_short
from marginnotes.factcheck import run_factcheck
from marginnotes.poller import poll_selected_topics
from marginnotes.preview import build_preview_html
from marginnotes.publish import publish_job
from marginnotes.qa import run_qa
from marginnotes.render import render_short
from marginnotes.research import run_research
from marginnotes.revise import run_revision
from marginnotes.sheets import ControlPanelClient
from marginnotes.suggest_topics import next_topic_id, suggest_and_push
from marginnotes.topic_memory import (
    get_highest_topic_num,
    load_topic_history,
    record_topics,
    sync_and_prune_sheet,
)
from marginnotes.visuals import build_job_visuals

app = FastAPI(title="Margin Notes Desktop Control App", version="0.1.0")


class SuggestTopicsRequest(BaseModel):
    count: int = 12
    focus: str = ""


class CustomTopicRequest(BaseModel):
    topic: str
    angle: str = ""
    sources: str = ""
    select_immediately: bool = True


class FeedbackRequest(BaseModel):
    feedback: str
    revise_newsletter: bool = True
    revise_short: bool = True


class GateApprovalRequest(BaseModel):
    approve_newsletter: bool | None = None
    approve_short: bool | None = None
    status: str | None = None


class SubscriberRequest(BaseModel):
    email: str
    name: str = ""


def _get_client() -> ControlPanelClient:
    try:
        return ControlPanelClient()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Google Sheet unavailable: {exc}") from exc


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "app": "margin-notes", "version": "0.1.0"}


@app.get("/api/topics")
def list_topics() -> dict[str, Any]:
    try:
        client = ControlPanelClient()
        return {"connected": True, "topics": client.get_topics()}
    except Exception as exc:
        return {"connected": False, "error": str(exc), "topics": []}


@app.post("/api/topics/suggest")
def api_suggest_topics(req: SuggestTopicsRequest | None = None) -> dict[str, Any]:
    client = _get_client()
    count = max(1, min(25, req.count if req else 12))
    focus = req.focus.strip() if req else ""
    try:
        added = suggest_and_push(client=client, count=count, focus=focus)
        return {"added": added}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/topics/custom")
def api_add_custom_topic(req: CustomTopicRequest) -> dict[str, Any]:
    client = _get_client()
    existing = client.get_topics()
    min_num = get_highest_topic_num(load_topic_history(), existing)
    job_id = next_topic_id(existing, min_num=min_num)
    status = "Selected" if req.select_immediately else "Suggested"
    client.add_topic(job_id=job_id, topic=req.topic.strip(), angle=req.angle.strip(), sources=req.sources.strip(), status=status)
    if req.select_immediately:
        sync_and_prune_sheet(client)
    return {"job_id": job_id, "status": status}


@app.post("/api/topics/{job_id}/select")
def api_select_topic(job_id: str) -> dict[str, Any]:
    client = _get_client()
    ok = client.update_topic(job_id, {"Status": "Selected"})
    if not ok:
        raise HTTPException(status_code=404, detail=f"Topic {job_id} not found")
    pruned = sync_and_prune_sheet(client)
    return {"job_id": job_id, "status": "Selected", "pruned": pruned}


@app.post("/api/topics/{job_id}/discard")
def api_discard_topic(job_id: str) -> dict[str, Any]:
    client = _get_client()
    removed = client.remove_topic(job_id)
    if not removed:
        raise HTTPException(status_code=404, detail=f"Topic {job_id} not found")
    record_topics([removed], outcome="discarded")
    return {"job_id": job_id, "discarded": True}


@app.post("/api/topics/cleanup")
def api_cleanup_topics() -> dict[str, Any]:
    client = _get_client()
    return sync_and_prune_sheet(client)


@app.post("/api/jobs/{job_id}/draft")
def api_run_draft_pipeline(job_id: str) -> dict[str, Any]:
    client = _get_client()
    poll_selected_topics(client=client)
    run_research(job_id)
    nl = draft_newsletter(job_id, sheet_client=client)
    sh = draft_short(job_id)
    fc = run_factcheck(job_id, sheet_client=client)
    return {
        "job_id": job_id,
        "status": "Drafted",
        "word_count": nl.word_count,
        "short_est_sec": sh.estimated_total_sec,
        "factcheck_flags": fc.flagged_count,
    }


@app.post("/api/jobs/{job_id}/revise")
def api_revise_job(job_id: str, req: FeedbackRequest) -> dict[str, Any]:
    client = _get_client()
    try:
        res = run_revision(
            job_id,
            req.feedback,
            revise_newsletter=req.revise_newsletter,
            revise_short=req.revise_short,
            sheet_client=client,
            sync_sheet=True,
        )
        run_factcheck(job_id, sheet_client=client, force=True)
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/gate")
def api_update_gate(job_id: str, req: GateApprovalRequest) -> dict[str, Any]:
    client = _get_client()
    updates: dict[str, Any] = {}
    if req.approve_newsletter is not None:
        updates["Approve Newsletter"] = req.approve_newsletter
    if req.approve_short is not None:
        updates["Approve Short"] = req.approve_short
    if req.status:
        updates["Status"] = req.status
    if updates:
        client.update_topic(job_id, updates)
        if req.status and jobs.get_job_file(job_id).exists():
            jobs.update_job_status(job_id, req.status)
    return {"job_id": job_id, "updated": updates}


@app.post("/api/jobs/{job_id}/push-docs")
def api_push_docs(job_id: str) -> dict[str, Any]:
    try:
        job_dir = jobs.get_job_dir(job_id)
        out: dict[str, Any] = {"job_id": job_id}
        if (job_dir / "article.md").exists():
            out["newsletter"] = push_newsletter_doc(job_id)
        if (job_dir / "short.json").exists():
            out["short"] = push_short_doc(job_id)
        return out
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/pull-docs")
def api_pull_docs(job_id: str) -> dict[str, Any]:
    try:
        return sync_job_docs_from_drive(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/prune")
def api_prune_job(job_id: str) -> dict[str, Any]:
    try:
        return prune_job_storage(job_id, include_intermediate_media=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/colab-prep")
def api_colab_prep(job_id: str) -> dict[str, Any]:
    try:
        build_job_visuals(job_id)
        return push_job_for_colab(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs/{job_id}/media")
def api_run_media(job_id: str) -> dict[str, Any]:
    client = _get_client()
    generate_audio(job_id)
    generate_captions(job_id)
    build_job_visuals(job_id)
    animate_scenes(job_id)
    generate_covers(job_id)
    render_short(job_id)
    qa = run_qa(job_id)
    build_preview_html(job_id)
    jobs.update_job_status(job_id, "Media Ready")
    client.update_topic(job_id, {"Status": "Media Ready"})
    return {"job_id": job_id, "status": "Media Ready", "qa_passed": qa["passed"]}


@app.post("/api/jobs/{job_id}/publish")
def api_publish(job_id: str, dry_run: bool = False) -> dict[str, Any]:
    client = _get_client()
    try:
        return publish_job(job_id, sheet_client=client, dry_run=dry_run)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}/artifacts")
def api_job_artifacts(job_id: str) -> dict[str, Any]:
    job_dir = jobs.get_job_dir(job_id)
    job_meta = jobs.load_job(job_id) if (job_dir / "job.json").exists() else {}
    return {
        "job_id": job_id,
        "exists": job_dir.exists(),
        "docs": job_meta.get("docs", {}),
        "article_md": (job_dir / "article.md").read_text(encoding="utf-8") if (job_dir / "article.md").exists() else "",
        "short_json": json.loads((job_dir / "short.json").read_text(encoding="utf-8")) if (job_dir / "short.json").exists() else None,
        "factcheck_md": (job_dir / "factcheck_report.md").read_text(encoding="utf-8") if (job_dir / "factcheck_report.md").exists() else "",
        "qa_report": json.loads((job_dir / "qa_report.json").read_text(encoding="utf-8")) if (job_dir / "qa_report.json").exists() else None,
        "has_video": (job_dir / "short.mp4").exists(),
        "has_preview": (job_dir / "preview.html").exists(),
    }


@app.get("/preview/{job_id}/{file_path:path}")
def serve_job_file(job_id: str, file_path: str) -> FileResponse:
    job_dir = jobs.get_job_dir(job_id).resolve()
    target = (job_dir / file_path).resolve()
    if not str(target).startswith(str(job_dir)) or not target.exists():
        raise HTTPException(status_code=404, detail="Artifact not found")
    return FileResponse(target)


@app.get("/api/subscribers")
def api_list_subscribers() -> dict[str, Any]:
    try:
        client = ControlPanelClient()
        return {"connected": True, "subscribers": client.get_subscribers(active_only=True)}
    except Exception as exc:
        return {"connected": False, "error": str(exc), "subscribers": []}


@app.post("/api/subscribers")
def api_add_subscriber(req: SubscriberRequest) -> dict[str, Any]:
    client = _get_client()
    try:
        added = client.add_subscriber(req.email, name=req.name)
        return {"email": req.email.strip().lower(), "added": added}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/subscribers/{email}")
def api_remove_subscriber(email: str) -> dict[str, Any]:
    client = _get_client()
    removed = client.remove_subscriber(email)
    return {"email": email, "removed": removed}


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Margin Notes — Desktop Control App</title>
<style>
  :root { --primary:#1A1A2E; --accent:#E94560; --bg:#FAF8F5; --card:#FFFFFF; --muted:#6B7280; --border:#E5E7EB; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,'Inter',sans-serif; background:var(--bg); color:#16161A; }
  header { background:var(--primary); color:#FAF8F5; padding:18px 28px; display:flex; justify-content:space-between; align-items:center; border-bottom:3px solid var(--accent); }
  main { max-width:1240px; margin:24px auto; padding:0 20px; display:grid; grid-template-columns:1.15fr 1fr; gap:22px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:20px; margin-bottom:20px; box-shadow:0 2px 12px rgba(0,0,0,.04); }
  h2 { margin:0 0 14px; font-size:1.1rem; color:var(--primary); }
  input, textarea { width:100%; padding:10px 12px; border:1px solid var(--border); border-radius:8px; font:inherit; margin-bottom:10px; }
  button { background:var(--primary); color:#fff; border:none; border-radius:8px; padding:9px 14px; font-weight:600; cursor:pointer; margin:3px 4px 3px 0; }
  button.accent { background:var(--accent); }
  button.outline { background:#fff; color:var(--primary); border:1px solid var(--border); }
  .topic-row { border:1px solid var(--border); border-radius:10px; padding:12px; margin-bottom:10px; cursor:pointer; }
  .topic-row.active { border-color:var(--accent); background:#FFF8F9; }
  .badge { display:inline-block; font-size:11px; font-weight:700; padding:3px 8px; border-radius:999px; background:#EEF2FF; color:var(--primary); }
  pre { background:#111827; color:#E5E7EB; padding:12px; border-radius:8px; max-height:260px; overflow:auto; font-size:12px; white-space:pre-wrap; }
  .toast { position:fixed; bottom:20px; right:20px; background:var(--primary); color:#fff; padding:12px 18px; border-radius:10px; display:none; }
</style>
</head>
<body>
<header>
  <div><strong>Margin Notes</strong> · Local Desktop Control App</div>
  <div style="display:flex;gap:8px;align-items:center">
    <input id="suggestFocus" placeholder="Optional theme (blank = broad mix)" style="width:240px;margin:0;padding:7px 10px" />
    <select id="suggestCount" style="padding:8px 10px;border-radius:8px;border:1px solid #374151;background:#111827;color:#fff;font:inherit">
      <option value="10">10 topics</option>
      <option value="12" selected>12 topics</option>
      <option value="15">15 topics</option>
      <option value="20">20 topics</option>
    </select>
    <button class="accent" onclick="suggestTopics()">+ Suggest Topics</button>
    <button class="outline" onclick="refreshAll()">Refresh</button>
  </div>
</header>
<main>
  <section>
    <div class="card">
      <h2>1. Add Custom Topic</h2>
      <input id="customTopic" placeholder="Topic headline..." />
      <input id="customAngle" placeholder="Theory lens / angle (optional)" />
      <input id="customSources" placeholder="Seed source URLs (comma-separated, optional)" />
      <button class="accent" onclick="addCustomTopic()">Add &amp; Select Topic</button>
    </div>
    <div class="card">
      <h2>2. Topics Pipeline (Google Sheet Sync)</h2>
      <div id="topicsList">Loading topics...</div>
    </div>
    <div class="card">
      <h2>Newsletter Subscribers</h2>
      <div style="display:flex;gap:8px">
        <input id="subEmail" placeholder="reader@example.com" />
        <input id="subName" placeholder="Name (optional)" />
      </div>
      <button onclick="addSubscriber()">Add Subscriber</button>
      <div id="subsList" style="margin-top:12px">Loading...</div>
    </div>
  </section>

  <section>
    <div class="card">
      <h2>3. Active Job Inspector — <span id="activeJobId">None</span></h2>
      <div>
        <button onclick="runStage('draft')">Run Research + Drafts</button>
        <button class="outline" onclick="runStage('push-docs')">Push to Google Docs</button>
        <button class="accent" onclick="runStage('pull-docs')">Pull Live Google Doc Edits</button>
        <button class="accent" onclick="setGate({status:'Draft Approved'})">Gate 1: Approve Drafts</button>
        <button class="outline" onclick="runStage('colab-prep')">Prep for Colab GPU (Sync to Drive)</button>
        <button onclick="runStage('media')">Produce Media + Render</button>
        <button class="outline" onclick="runStage('prune')">Clean Old Versions</button>
      </div>
      <div style="margin-top:10px">
        <button class="outline" onclick="setGate({approve_newsletter:true})">Tick Approve Newsletter</button>
        <button class="outline" onclick="setGate({approve_short:true})">Tick Approve Short</button>
        <button class="accent" onclick="runStage('publish')">Gate 2: Publish Approved</button>
      </div>
      <hr style="border:none;border-top:1px solid var(--border);margin:14px 0"/>
      <h2>Feedback Iteration Loop</h2>
      <textarea id="feedbackBox" rows="3" placeholder="Enter feedback for newsletter and/or Short..."></textarea>
      <button onclick="reviseJob(true,false)">Revise Newsletter Only</button>
      <button onclick="reviseJob(false,true)">Revise Short Only</button>
      <button class="accent" onclick="reviseJob(true,true)">Revise Both</button>
    </div>
    <div class="card">
      <h2>Preview &amp; Artifacts</h2>
      <div id="previewLinks"></div>
      <h3>Newsletter Draft</h3>
      <pre id="articleBox">Select a job to inspect.</pre>
      <h3>Fact-Check Report</h3>
      <pre id="fcBox">—</pre>
    </div>
  </section>
</main>
<div id="toast" class="toast"></div>
<script>
let currentJob = null;
function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg; el.style.display = 'block';
  setTimeout(() => el.style.display = 'none', 3200);
}
async function api(url, opts={}) {
  const r = await fetch(url, {headers:{'Content-Type':'application/json'}, ...opts});
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || 'Request failed');
  return data;
}
async function refreshAll() {
  const t = await api('/api/topics');
  const list = document.getElementById('topicsList');
  if (!t.connected) { list.innerHTML = `<p style="color:#E94560">${t.error}</p>`; }
  else if (!t.topics.length) { list.innerHTML = '<p>No topics yet. Click "+ Suggest Topics" or add a custom one.</p>'; }
  else {
    list.innerHTML = t.topics.map(r => `
      <div class="topic-row ${currentJob===r.ID?'active':''}" onclick="selectJob('${r.ID}')">
        <span class="badge">${r.ID}</span> <span class="badge">${r.Status||'Suggested'}</span>
        ${(r.Status||'Suggested')==='Suggested' ? `<button class="accent" style="float:right;padding:4px 10px;font-size:12px" onclick="event.stopPropagation();markSelected('${r.ID}')">Select</button>` : ''}
        <div><strong>${r.Topic}</strong></div>
        <div style="font-size:12px;color:#6B7280">${r.Angle||''}</div>
        <div style="font-size:11px;margin-top:6px">
          Approve NL: ${r['Approve Newsletter']?'YES':'no'} · Approve Short: ${r['Approve Short']?'YES':'no'}
        </div>
      </div>`).join('');
  }
  const s = await api('/api/subscribers');
  document.getElementById('subsList').innerHTML = (s.subscribers||[]).map(x =>
    `<div style="display:flex;justify-content:space-between;padding:4px 0"><span>${x.Email} ${x.Name?`(${x.Name})`:''}</span><button class="outline" onclick="removeSubscriber('${x.Email}')">Remove</button></div>`
  ).join('') || '<small>No active subscribers yet.</small>';
}
async function selectJob(id) {
  currentJob = id;
  document.getElementById('activeJobId').textContent = id;
  refreshAll();
  const a = await api(`/api/jobs/${id}/artifacts`);
  document.getElementById('articleBox').textContent = a.article_md || '(No draft yet)';
  document.getElementById('fcBox').textContent = a.factcheck_md || '(No fact-check report yet)';
  const nlDoc = a.docs && a.docs.newsletter && a.docs.newsletter.url;
  const shDoc = a.docs && a.docs.short && a.docs.short.url;
  document.getElementById('previewLinks').innerHTML =
    (nlDoc ? `<a href="${nlDoc}" target="_blank" style="margin-right:12px;font-weight:600">Edit Newsletter in Google Docs &rarr;</a>` : '') +
    (shDoc ? `<a href="${shDoc}" target="_blank" style="margin-right:12px;font-weight:600">Edit Short Script in Google Docs &rarr;</a>` : '') +
    (a.has_preview ? `<a href="/preview/${id}/preview.html" target="_blank">Open Full Gate 2 Preview &rarr;</a> ` : '') +
    (a.has_video ? `<div style="margin-top:10px"><video controls width="240" src="/preview/${id}/short.mp4"></video></div>` : '');
}
async function markSelected(id) {
  await api(`/api/topics/${id}/select`, {method:'POST'});
  currentJob = id;
  toast(`Selected ${id}!`);
  selectJob(id);
}
async function suggestTopics() {
  const count = parseInt(document.getElementById('suggestCount').value, 10) || 12;
  const focus = document.getElementById('suggestFocus').value.trim();
  toast(`Fetching 20+ India feeds & suggesting ${count} diverse topics...`);
  try {
    const res = await api('/api/topics/suggest', {method:'POST', body:JSON.stringify({count, focus})});
    toast(`Added ${(res.added||[]).length} topics!`);
    refreshAll();
  } catch(e) { toast('Error: ' + e.message); }
}
async function addCustomTopic() {
  const topic = document.getElementById('customTopic').value;
  if (!topic.trim()) return toast('Enter a topic first');
  const res = await api('/api/topics/custom',{method:'POST',body:JSON.stringify({topic, angle:document.getElementById('customAngle').value, sources:document.getElementById('customSources').value})});
  toast(`Added ${res.job_id}`); currentJob = res.job_id; refreshAll();
}
async function runStage(stage) {
  if (!currentJob) return toast('Select a job first');
  toast(`Running ${stage} on ${currentJob}...`);
  try { await api(`/api/jobs/${currentJob}/${stage}`, {method:'POST'}); toast(`${stage} finished!`); selectJob(currentJob); }
  catch(e) { toast('Error: ' + e.message); }
}
async function setGate(body) {
  if (!currentJob) return toast('Select a job first');
  await api(`/api/jobs/${currentJob}/gate`, {method:'POST', body:JSON.stringify(body)});
  toast('Updated gate flags!'); refreshAll();
}
async function reviseJob(nl, sh) {
  if (!currentJob) return toast('Select a job first');
  const feedback = document.getElementById('feedbackBox').value;
  if (!feedback.trim()) return toast('Write feedback first');
  toast('Revising...');
  await api(`/api/jobs/${currentJob}/revise`, {method:'POST', body:JSON.stringify({feedback, revise_newsletter:nl, revise_short:sh})});
  toast('Revision complete!'); selectJob(currentJob);
}
async function addSubscriber() {
  const email = document.getElementById('subEmail').value;
  const name = document.getElementById('subName').value;
  await api('/api/subscribers', {method:'POST', body:JSON.stringify({email, name})});
  document.getElementById('subEmail').value=''; document.getElementById('subName').value='';
  toast('Subscriber saved!'); refreshAll();
}
async function removeSubscriber(email) {
  await api(`/api/subscribers/${encodeURIComponent(email)}`, {method:'DELETE'});
  toast('Subscriber removed'); refreshAll();
}
refreshAll();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(DASHBOARD_HTML)


def run_desktop_app(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    """Start the local Margin Notes Desktop Web App server."""
    import uvicorn

    url = f"http://{host}:{port}"
    print(f"Margin Notes Desktop Web App running at {url}")
    if open_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=host, port=port, log_level="info")
