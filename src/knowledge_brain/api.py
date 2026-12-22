"""FastAPI backend for the Knowledge Brain web dashboard."""

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from knowledge_brain.cli import (
    estimate_tokens,
    find_handover,
    get_git_info,
    validate_content,
)
from knowledge_brain.store import list_checkpoints, record_checkpoint

app = FastAPI(title="Knowledge Brain Dashboard", version="0.1.0")

STATIC_DIR = Path(__file__).parent / "static"


def get_project_dir() -> Path:
    return Path(os.environ.get("KB_PROJECT_DIR") or Path.cwd()).resolve()


def run_script(project_dir: Path, script_name: str, payload: dict) -> dict:
    script = project_dir / "scripts" / script_name
    if not script.is_file():
        raise HTTPException(status_code=404, detail=f"Script not found: {script_name}")
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail=proc.stderr.strip() or f"{script_name} exited with {proc.returncode}",
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"raw": proc.stdout}


class HandoffUpdate(BaseModel):
    content: str


class PreRequest(BaseModel):
    event: str = "BeforeAgent"
    prompt: str = ""
    token_budget: int | None = None


class PostRequest(BaseModel):
    agent: str = "Gemini"
    summary: str = ""
    decisions: list[str] = []
    errors: list[str] = []
    next_step: str = ""


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
def api_status():
    project_dir = get_project_dir()
    handoff = find_handover(project_dir)
    git_info = get_git_info(project_dir)
    history = list_checkpoints(project_dir, limit=100)
    if not handoff:
        return {
            "project_dir": str(project_dir),
            "handover_file": None,
            "valid": False,
            "warnings": ["Handover file missing"],
            "tokens_estimate": 0,
            "git_revision": git_info["revision"] or ("uncommitted" if git_info["is_git"] else "not a git repo"),
            "modified_files": len(git_info["dirty_files"]),
            "checkpoints_count": len(history),
        }
    content = handoff.read_text(encoding="utf-8")
    warnings = validate_content(content)
    return {
        "project_dir": str(project_dir),
        "handover_file": handoff.name,
        "valid": True,
        "warnings": warnings,
        "tokens_estimate": estimate_tokens(content),
        "git_revision": git_info["revision"] or ("uncommitted" if git_info["is_git"] else "not a git repo"),
        "modified_files": len(git_info["dirty_files"]),
        "checkpoints_count": len(history),
    }


@app.get("/api/handoff")
def api_get_handoff():
    project_dir = get_project_dir()
    handoff = find_handover(project_dir)
    if not handoff:
        raise HTTPException(status_code=404, detail="Handover file not found")
    return {
        "filename": handoff.name,
        "content": handoff.read_text(encoding="utf-8"),
    }


@app.put("/api/handoff")
def api_update_handoff(body: HandoffUpdate):
    project_dir = get_project_dir()
    handoff = find_handover(project_dir) or (project_dir / "HANDOFF.md")
    handoff.write_text(body.content, encoding="utf-8")
    warnings = validate_content(body.content)
    return {
        "filename": handoff.name,
        "tokens_estimate": estimate_tokens(body.content),
        "warnings": warnings,
    }


@app.get("/api/history")
def api_history(limit: int = 30):
    project_dir = get_project_dir()
    return {"checkpoints": list_checkpoints(project_dir, limit=limit)}


@app.post("/api/pre")
def api_pre(body: PreRequest):
    project_dir = get_project_dir()
    payload = {
        "cwd": str(project_dir),
        "hook_event_name": body.event,
        "prompt": body.prompt,
    }
    if body.token_budget:
        payload["token_budget"] = body.token_budget
    result = run_script(project_dir, "preexecution.py", payload)
    handoff = find_handover(project_dir)
    tokens = estimate_tokens(handoff.read_text(encoding="utf-8")) if handoff else None
    git_rev = get_git_info(project_dir)["revision"]
    record_checkpoint(
        project_dir,
        phase="pre",
        agent=body.event,
        summary=body.prompt or "Pre-execution checkpoint",
        git_revision=git_rev,
        tokens_estimate=tokens,
    )
    return result


@app.post("/api/post")
def api_post(body: PostRequest):
    project_dir = get_project_dir()
    payload = {
        "cwd": str(project_dir),
        "hook_event_name": "AfterAgent",
        "agent": body.agent,
        "summary": body.summary,
        "decisions": body.decisions,
        "errors": body.errors,
        "next_step": body.next_step,
    }
    result = run_script(project_dir, "postexecution.py", payload)
    handoff = find_handover(project_dir)
    tokens = estimate_tokens(handoff.read_text(encoding="utf-8")) if handoff else None
    git_rev = get_git_info(project_dir)["revision"]
    record_checkpoint(
        project_dir,
        phase="post",
        agent=body.agent,
        summary=body.summary or "Post-execution checkpoint",
        git_revision=git_rev,
        tokens_estimate=tokens,
    )
    return result
