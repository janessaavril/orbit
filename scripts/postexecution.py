import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HANDOVER_FILENAMES = ("HANDOFF.md", "PROJECT_CONTEXT.md")

SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.DOTALL), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{16,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|access[_-]?token)\s*[:=]\s*['\"]?([^\s'\",;]{6,})['\"]?"), r"\1=[REDACTED]"),
)


def redact_secrets(text: str) -> str:
    redacted = text
    for pattern, replacement in SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def find_handover(project_dir: Path) -> Path:
    for name in HANDOVER_FILENAMES:
        candidate = project_dir / name
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Handover file missing. Expected one of: {', '.join(HANDOVER_FILENAMES)}"
    )


def get_git_info(project_dir: Path) -> dict:
    info = {"is_git": False, "revision": None, "changed_files": []}
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if rev.returncode == 0:
            info["is_git"] = True
            info["revision"] = rev.stdout.strip() or None
        status = subprocess.run(
            ["git", "status", "--short"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if status.returncode == 0:
            info["is_git"] = True
            lines = [line.strip() for line in status.stdout.splitlines() if line.strip()]
            info["changed_files"] = lines[:30]
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return info


def format_list(items) -> str:
    if not items:
        return "None recorded."
    if isinstance(items, str):
        return redact_secrets(items).strip() or "None recorded."
    return "\n".join(f"  - {redact_secrets(str(item)).strip()}" for item in items if str(item).strip())


def run():
    event = json.load(sys.stdin)

    project_dir = Path(event.get("cwd") or Path.cwd()).resolve()
    handoff = find_handover(project_dir)

    git_info = get_git_info(project_dir)
    revision_text = git_info["revision"] or ("uncommitted/no-commits" if git_info["is_git"] else "not a git repo")

    agent = event.get("agent") or event.get("source") or "unknown"
    raw_summary = (
        event.get("summary")
        or event.get("last_assistant_message")
        or event.get("assistant_message")
        or event.get("response")
        or ""
    )
    safe_summary = redact_secrets(str(raw_summary)).strip()
    if len(safe_summary) > 1000:
        safe_summary = safe_summary[:1000] + "..."

    changed_files_block = (
        "\n".join(f"  - `{f}`" for f in git_info["changed_files"])
        if git_info["changed_files"]
        else "  - None detected via git status"
    )

    lines = [
        "",
        "---",
        "",
        "## Post-Execution Checkpoint",
        "",
        f"- Time: {datetime.now().isoformat(timespec='seconds')}",
        f"- Agent: {agent}",
        f"- Git Revision: {revision_text}",
        "- Verified Workspace Changes (git status):",
        changed_files_block,
        f"- Reported Summary: {safe_summary if safe_summary else 'No summary provided'}",
    ]

    if event.get("decisions"):
        lines.append("- Decisions:")
        lines.append(format_list(event["decisions"]))
    if event.get("errors"):
        lines.append("- Errors:")
        lines.append(format_list(event["errors"]))
    if event.get("next_step"):
        lines.append(f"- Next Step: {redact_secrets(str(event['next_step'])).strip()}")

    lines.append("")

    with handoff.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines))

    event_name = event.get("hook_event_name")
    output = {
        "status": "updated",
        "file": str(handoff),
        "git_revision": revision_text,
        "verified_changed_files": len(git_info["changed_files"]),
    }
    if event_name:
        output["hookEventName"] = event_name

    print(json.dumps(output))


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print(f"Post-execution checkpoint failed: {error}", file=sys.stderr)
        sys.exit(2)
