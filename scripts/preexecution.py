import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_TOKEN_BUDGET = 1500
CHARS_PER_TOKEN = 4

HANDOVER_FILENAMES = ("HANDOFF.md", "PROJECT_CONTEXT.md")

# Each entry is (label, tuple of accepted heading substrings, case-insensitive)
REQUIRED_SECTIONS = (
    ("objective", ("project objective", "project goal")),
    ("completed", ("completed work", "completed")),
    ("pending", ("pending tasks", "pending")),
    ("decisions", ("important decisions", "decisions")),
)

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
    info = {"is_git": False, "revision": None, "dirty_files": []}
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
            info["dirty_files"] = lines[:20]
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return info


def validate_handover(content: str) -> list[str]:
    warnings = []
    if not content.strip():
        raise ValueError("Handover file is empty")

    headings = [
        line.lstrip("#").strip().lower()
        for line in content.splitlines()
        if line.lstrip().startswith("#")
    ]
    for label, accepted in REQUIRED_SECTIONS:
        if not any(any(term in h for term in accepted) for h in headings):
            warnings.append(f"Missing recommended section: {label}")
    return warnings


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def apply_token_budget(content: str, token_budget: int) -> tuple[str, bool]:
    max_chars = max(200, token_budget * CHARS_PER_TOKEN)
    if len(content) <= max_chars:
        return content, False

    marker = "\n\n... [truncated to fit token budget; see full handover file] ...\n\n"
    usable = max(100, max_chars - len(marker))
    head_len = int(usable * 0.65)
    tail_len = usable - head_len
    trimmed = content[:head_len].rstrip() + marker + content[-tail_len:].lstrip()
    return trimmed, True


def get_token_budget(event: dict) -> int:
    raw = event.get("token_budget") or os.environ.get("KB_TOKEN_BUDGET")
    if raw is None:
        return DEFAULT_TOKEN_BUDGET
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_TOKEN_BUDGET
    except (TypeError, ValueError):
        return DEFAULT_TOKEN_BUDGET


def run():
    event = json.load(sys.stdin)

    project_dir = Path(event.get("cwd") or Path.cwd()).resolve()
    handoff = find_handover(project_dir)

    existing_content = handoff.read_text(encoding="utf-8")
    warnings = validate_handover(existing_content)

    git_info = get_git_info(project_dir)
    revision_text = git_info["revision"] or ("uncommitted/no-commits" if git_info["is_git"] else "not a git repo")

    raw_task = (
        event.get("prompt")
        or event.get("user_message")
        or event.get("message")
        or ""
    )
    safe_task = redact_secrets(str(raw_task)).strip()
    if len(safe_task) > 500:
        safe_task = safe_task[:500] + "..."

    checkpoint = f"""

---

## Incoming Task Checkpoint

- Time: {datetime.now().isoformat(timespec="seconds")}
- Git Revision: {revision_text}
- Modified Files Count: {len(git_info["dirty_files"])}
- Task: {safe_task if safe_task else "Task details not provided"}
- Status: Received - awaiting implementation
"""

    with handoff.open("a", encoding="utf-8") as file:
        file.write(checkpoint)

    updated_content = redact_secrets(handoff.read_text(encoding="utf-8"))
    token_budget = get_token_budget(event)
    selected_context, was_truncated = apply_token_budget(updated_content, token_budget)

    header_lines = [
        f"[Knowledge Brain Pre-Execution | File: {handoff.name} | Git: {revision_text} | ~{estimate_tokens(selected_context)} tokens]"
    ]
    if warnings:
        header_lines.append("Warnings: " + "; ".join(warnings))
    if was_truncated:
        header_lines.append(f"Note: Context trimmed to fit {token_budget}-token budget.")

    full_context = "\n".join(header_lines) + "\n\n" + selected_context

    event_name = event.get("hook_event_name")

    if event_name in ("UserPromptSubmit", "BeforeAgent"):
        output = {
            "hookSpecificOutput": {
                "hookEventName": event_name,
                "additionalContext": full_context,
            }
        }
        if warnings:
            output["systemMessage"] = "Knowledge Brain warnings: " + "; ".join(warnings)
    else:
        output = {
            "systemMessage": "Unknown hook event: " + str(event_name),
            "additionalContext": full_context,
        }

    print(json.dumps(output))


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print(f"Checkpoint failed: {error}", file=sys.stderr)
        sys.exit(2)
