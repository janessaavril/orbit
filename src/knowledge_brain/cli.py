import argparse
import json
import subprocess
import sys
from pathlib import Path

from knowledge_brain.store import list_checkpoints, record_checkpoint

HANDOVER_FILENAMES = ("HANDOFF.md", "PROJECT_CONTEXT.md")
REQUIRED_SECTIONS = (
    ("objective", ("project objective", "project goal")),
    ("completed", ("completed work", "completed")),
    ("pending", ("pending tasks", "pending")),
    ("decisions", ("important decisions", "decisions")),
)

STARTER_HANDOFF = """# Knowledge Brain - Project Handoff

## 1. Project Objective
Describe the goal of this project.

## 2. Technology Stack
- Python

## 3. Completed Work
- Initialized Knowledge Brain handover.

## 4. Current Progress
- Ready to begin work.

## 5. Important Decisions
- Preserve context in Markdown.

## 6. Current Task
Not started yet.

## 7. Pending Tasks
- Define initial tasks.

## 8. Errors and Issues
None recorded.

## 9. Exact Next Step
Start the first task.

## 10. Last Updated
Initial setup.
"""

STARTER_AGENTS = """# Project Instructions

## Before Every Task
1. Read HANDOFF.md.
2. Inspect relevant source files.
3. Preserve existing decisions.

## After Every Task
1. Update HANDOFF.md with completed work, modified files, test results, and the exact next step.
"""


def find_handover(project_dir: Path) -> Path | None:
    for name in HANDOVER_FILENAMES:
        candidate = project_dir / name
        if candidate.is_file():
            return candidate
    return None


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
            info["dirty_files"] = [
                line.strip() for line in status.stdout.splitlines() if line.strip()
            ]
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return info


def validate_content(content: str) -> list[str]:
    warnings = []
    if not content.strip():
        return ["Handover file is empty."]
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
    return max(1, (len(text) + 3) // 4)


def run_hook_script(project_dir: Path, script_name: str, payload: dict) -> int:
    script = project_dir / "scripts" / script_name
    if not script.is_file():
        print(f"Script not found: {script}", file=sys.stderr)
        return 2
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)
    return proc.returncode


def cmd_init(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    project_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        project_dir / "HANDOFF.md": STARTER_HANDOFF,
        project_dir / "AGENTS.md": STARTER_AGENTS,
    }
    for path, content in targets.items():
        if path.exists() and not args.force:
            print(f"Skipped existing: {path}")
        else:
            path.write_text(content, encoding="utf-8")
            print(f"Created: {path}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    handoff = find_handover(project_dir)
    if not handoff:
        print(
            f"ERROR: Missing handover file in {project_dir} "
            f"(expected one of: {', '.join(HANDOVER_FILENAMES)})",
            file=sys.stderr,
        )
        return 2
    content = handoff.read_text(encoding="utf-8")
    warnings = validate_content(content)
    if warnings:
        print(f"VALID with warnings ({handoff.name}):")
        for w in warnings:
            print(f"  - {w}")
        return 0
    print(f"VALID ({handoff.name}, ~{estimate_tokens(content)} tokens)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    handoff = find_handover(project_dir)
    git_info = get_git_info(project_dir)
    rev = git_info["revision"] or (
        "uncommitted/no-commits" if git_info["is_git"] else "not a git repo"
    )
    print(f"Project: {project_dir}")
    print(f"Git revision: {rev}")
    print(f"Modified files: {len(git_info['dirty_files'])}")
    if not handoff:
        print("Handover: MISSING")
        return 2
    content = handoff.read_text(encoding="utf-8")
    warnings = validate_content(content)
    print(f"Handover: {handoff.name} (~{estimate_tokens(content)} tokens)")
    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f"  - {w}")
    return 0


def cmd_pre(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    payload = {
        "cwd": str(project_dir),
        "hook_event_name": args.event,
        "prompt": args.prompt,
    }
    if args.token_budget:
        payload["token_budget"] = args.token_budget
    rc = run_hook_script(project_dir, "preexecution.py", payload)
    if rc == 0:
        handoff = find_handover(project_dir)
        tokens = estimate_tokens(handoff.read_text(encoding="utf-8")) if handoff else None
        git_rev = get_git_info(project_dir)["revision"]
        record_checkpoint(
            project_dir,
            phase="pre",
            agent=args.event,
            summary=args.prompt or "Pre-execution checkpoint",
            git_revision=git_rev,
            tokens_estimate=tokens,
        )
    return rc


def cmd_post(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    payload = {
        "cwd": str(project_dir),
        "hook_event_name": "AfterAgent",
        "agent": args.agent,
        "summary": args.summary,
    }
    if args.next_step:
        payload["next_step"] = args.next_step
    if args.decision:
        payload["decisions"] = args.decision
    if args.error:
        payload["errors"] = args.error
    rc = run_hook_script(project_dir, "postexecution.py", payload)
    if rc == 0:
        handoff = find_handover(project_dir)
        tokens = estimate_tokens(handoff.read_text(encoding="utf-8")) if handoff else None
        git_rev = get_git_info(project_dir)["revision"]
        record_checkpoint(
            project_dir,
            phase="post",
            agent=args.agent,
            summary=args.summary or "Post-execution checkpoint",
            git_revision=git_rev,
            tokens_estimate=tokens,
        )
    return rc


def cmd_history(args: argparse.Namespace) -> int:
    project_dir = Path(args.dir).resolve()
    rows = list_checkpoints(project_dir, limit=args.limit)
    if not rows:
        print("No checkpoint history recorded yet.")
        return 0
    for row in rows:
        rev = row["git_revision"] or "no-git"
        tok = f"~{row['tokens_estimate']} tok" if row["tokens_estimate"] else "-"
        print(
            f"#{row['id']} [{row['timestamp']}] {row['phase']} ({row['agent']}) "
            f"| git:{rev} | {tok} | {row['summary']}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kb",
        description="Knowledge Brain: cross-assistant project continuity CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize HANDOFF.md and AGENTS.md")
    p_init.add_argument("--dir", default=".", help="Project directory")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing files")
    p_init.set_defaults(func=cmd_init)

    p_val = sub.add_parser("validate", help="Validate handover file")
    p_val.add_argument("--dir", default=".", help="Project directory")
    p_val.set_defaults(func=cmd_validate)

    p_status = sub.add_parser("status", help="Show handover and git status")
    p_status.add_argument("--dir", default=".", help="Project directory")
    p_status.set_defaults(func=cmd_status)

    p_pre = sub.add_parser("pre", help="Run pre-execution checkpoint")
    p_pre.add_argument("--dir", default=".", help="Project directory")
    p_pre.add_argument("--prompt", default="", help="Incoming task prompt")
    p_pre.add_argument("--event", default="BeforeAgent", help="Hook event name")
    p_pre.add_argument("--token-budget", type=int, default=None, help="Token budget")
    p_pre.set_defaults(func=cmd_pre)

    p_post = sub.add_parser("post", help="Run post-execution checkpoint")
    p_post.add_argument("--dir", default=".", help="Project directory")
    p_post.add_argument("--agent", default="unknown", help="Assistant name")
    p_post.add_argument("--summary", default="", help="Task summary")
    p_post.add_argument("--next-step", default="", help="Exact next step")
    p_post.add_argument("--decision", action="append", default=[], help="Decision (repeatable)")
    p_post.add_argument("--error", action="append", default=[], help="Error (repeatable)")
    p_post.set_defaults(func=cmd_post)

    p_hist = sub.add_parser("history", help="Show SQLite checkpoint history")
    p_hist.add_argument("--dir", default=".", help="Project directory")
    p_hist.add_argument("--limit", type=int, default=20, help="Max entries to show")
    p_hist.set_defaults(func=cmd_history)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
