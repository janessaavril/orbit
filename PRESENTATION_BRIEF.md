# Knowledge Brain — Presentation Brief

> Ready-to-use summary for generating a PowerPoint deck.

## 1. Title Slide
- **Title:** Knowledge Brain
- **Subtitle:** Cross-Assistant Project Continuity CLI & Hook System
- **Pitch:** Automatically captures coding decisions, progress, and unfinished tasks in a portable Markdown handover so development continues seamlessly across AI coding assistants without pasting full chat histories.

## 2. The Problem
- AI coding assistants hit chat, context-window, or usage limits mid-project.
- Switching between assistants (e.g., Gemini/Antigravity ↔ Codex) requires pasting long chat histories.
- Full chat transfers waste input tokens and bury key decisions inside repeated explanations, failed attempts, and unrelated discussion.

## 3. Proposed Solution
- Maintain a concise, continuously updated Markdown handover file (`HANDOFF.md` / `PROJECT_CONTEXT.md`) alongside the project.
- **Pre-execution layer:** validates the handover, checks git revision, redacts secrets, trims context to a token budget, and injects it before the next prompt.
- **Post-execution layer:** records git-verified changed files, decisions, summaries, and next steps after each task.
- **Unified CLI (`kb`) + optional SQLite memory:** manages project initialization, validation, status, checkpoints, and history.

## 4. Architecture
```text
Antigravity / Gemini / Codex
          |
   Pre-execution hook (preexecution.py)
   - Validate sections & freshness
   - Redact secrets
   - Check git revision & modified files
   - Apply token budget (default 1500 tokens)
          |
   Assistant executes task
          |
   Post-execution hook (postexecution.py)
   - Record git-verified changes
   - Redact secrets
   - Append checkpoint & next step
          |
   HANDOFF.md  +  .knowledge_brain.db (SQLite)
```

## 5. What Was Actually Built
| Component | Path | Purpose |
| --- | --- | --- |
| Project instructions | `AGENTS.md` | Instructs assistants to read `HANDOFF.md` before and update it after every task |
| Handover file | `HANDOFF.md` | Portable Markdown continuity artifact |
| Pre-execution hook | `scripts/preexecution.py` | Validation, required sections, secret redaction, git check, token budget |
| Post-execution hook | `scripts/postexecution.py` | Appends checkpoint with git-verified changed files & secret redaction |
| Codex hook config | `.codex/hooks.json` | Wires `UserPromptSubmit` → `preexecution.py` and `Stop` → `postexecution.py` |
| Gemini hook config | `.gemini/settings.json` | Wires `BeforeAgent` → `preexecution.py` and `AfterAgent` → `postexecution.py` |
| CLI package | `src/knowledge_brain/cli.py` | `kb init`, `kb status`, `kb validate`, `kb pre`, `kb post`, `kb history` |
| SQLite memory store | `src/knowledge_brain/store.py` | Stores checkpoint history in `.knowledge_brain.db` with secret redaction |
| Distributable wheel | `dist/knowledge_brain-0.1.0-py3-none-any.whl` | Zero-dependency pip-installable CLI (9.4 KB) |
| Optional Web Dashboard | `src/knowledge_brain/api.py` + `static/index.html` | FastAPI + dark-mode UI (`#0b0f17`) to view/edit `HANDOFF.md`, run hooks, and browse history |

## 6. Key Technical Decisions
- **Markdown-first portability:** human-readable, diff-friendly, works with any assistant.
- **Stdlib-only CLI & hooks:** fast, lightweight, zero external dependencies required for core continuity.
- **Secret redaction by default:** strips API keys (`sk-...`, `AIza...`, `ghp_...`, `AKIA...`), Bearer tokens, private keys, and `password`/`secret`/`token` assignments before writing to `HANDOFF.md` or SQLite.
- **Evidence over claims:** post-execution records `git status --short` alongside assistant summaries.
- **Token-budget control:** trims context cleanly (default `1500` tokens) when the handover grows.
- **Global CLI distribution:** packaged as `knowledge_brain-0.1.0-py3-none-any.whl` and added to User `PATH` so `kb` works in any folder.

## 7. Live Verification & Demo Results
1. **CLI & SQLite E2E Test (temp folder):**
   - `kb init` → `kb validate` → Gemini `pre` → Gemini `post` → Codex `pre` → `kb history` all exited `0`.
   - Secret redaction verified in both `HANDOFF.md` and SQLite history (`api_key=[REDACTED]`).
   - Context stayed concise (`~177` → `~300` tokens).
2. **Real Cross-Assistant Coding Handoff (Antigravity → Codex CLI):**
   - Installed Node.js LTS (`26.15.1`) and `@openai/codex` (`0.179.0`).
   - Antigravity created `demo_handoff/app.py` with `get_app_name()` and a `# TODO` stub, updating `HANDOFF.md`.
   - Codex CLI (`v0.179.0`, `4,485` tokens, `28s`) read `HANDOFF.md`, implemented `greet(name: str) -> str`, and updated `HANDOFF.md`.
   - Runtime test passed: `Hello, Knowledge Brain! Welcome to Knowledge Brain Demo.`
3. **Web Dashboard Verification:**
   - FastAPI + `uvicorn` installed; all routes (`/`, `/api/status`, `/api/handoff`, `/api/history`, `/api/pre`, `/api/post`) verified.

## 8. Limitations & Current Notes
- Gemini CLI individual auth redirects to Antigravity, so the live workflow uses **Antigravity + Codex CLI**.
- The project directory is not yet a git repository (`git status` reports `not a git repo`); running `git init` enables full revision tracking.
- The pre-execution layer is a context-control gate, not a full security boundary; retrieved content is treated as untrusted data.

## 9. Future Roadmap
- Initialize git repository and commit history tracking.
- Add LLM-powered semantic summarization in `postexecution.py`.
- Publish the `kb` wheel to PyPI or GitHub Releases.
- Benchmark token usage and task completion rate against a full-history baseline.
- Add adapters for additional coding assistants.

## 10. Suggested Slide Outline (8–10 Slides)
1. Title & Pitch
2. The Problem (chat limits, wasted tokens, lost decisions)
3. Proposed Solution (portable handover + pre/post gates)
4. System Architecture Diagram
5. Key Features & Security (validation, secret redaction, token budget)
6. CLI & Packaging (`kb` commands + `.whl` distribution)
7. Live Demo: Antigravity → Codex Coding Handoff
8. Verified Results & Metrics
9. Limitations & Next Steps
10. Summary / Q&A
