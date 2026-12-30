"""SQLite draft and edit-history persistence helpers for WorkerServer (AUD2-15)."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path
from typing import Any


def project_sqlite_path(xml_path: Path, db_path: Path | None = None) -> Path:
    """Keep desktop drafts, history, and record cache out of the mod folder when possible."""
    if db_path is not None:
        return Path(db_path)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        key = hashlib.sha256(str(xml_path.resolve()).encode("utf-8")).hexdigest()[:12]
        return Path(local_app) / "ModQA" / "projects" / key / "project.sqlite"
    return xml_path.parent / ".qa_drafts.sqlite"


def open_drafts_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS desktop_drafts (
            project_key TEXT NOT NULL,
            record_id TEXT NOT NULL,
            base_text TEXT NOT NULL,
            draft_text TEXT NOT NULL,
            revision INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (project_key, record_id)
        )"""
    )
    return conn


def open_history_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS desktop_history (
            project_key TEXT NOT NULL,
            op_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            edits_json TEXT NOT NULL,
            backup_path TEXT NOT NULL,
            journal_path TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            author TEXT NOT NULL,
            undone INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (project_key, op_id)
        )"""
    )
    return conn
