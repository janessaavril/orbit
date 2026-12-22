"""Optional SQLite history store for Knowledge Brain checkpoints."""

import re
import sqlite3
from datetime import datetime
from pathlib import Path

DB_FILENAME = ".knowledge_brain.db"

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


def get_db_path(project_dir: Path) -> Path:
    return project_dir / DB_FILENAME


def init_db(project_dir: Path) -> Path:
    db_path = get_db_path(project_dir)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                phase TEXT NOT NULL,
                agent TEXT NOT NULL,
                git_revision TEXT,
                summary TEXT NOT NULL,
                tokens_estimate INTEGER
            )
            """
        )
        conn.commit()
    return db_path


def record_checkpoint(
    project_dir: Path,
    phase: str,
    agent: str,
    summary: str,
    git_revision: str | None = None,
    tokens_estimate: int | None = None,
) -> int:
    db_path = init_db(project_dir)
    with sqlite3.connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO checkpoints (timestamp, phase, agent, git_revision, summary, tokens_estimate)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now().isoformat(timespec="seconds"),
                phase,
                agent,
                git_revision,
                redact_secrets(summary),
                tokens_estimate,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def list_checkpoints(project_dir: Path, limit: int = 20) -> list[dict]:
    db_path = get_db_path(project_dir)
    if not db_path.is_file():
        return []
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, timestamp, phase, agent, git_revision, summary, tokens_estimate
            FROM checkpoints
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
