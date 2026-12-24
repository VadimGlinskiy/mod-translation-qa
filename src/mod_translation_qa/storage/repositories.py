from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from mod_translation_qa.core.models import QaRunResult


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class QaRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def ensure_project(self, name: str, path: str | None = None) -> int:
        row = self.conn.execute("SELECT id FROM projects WHERE name = ?", (name,)).fetchone()
        if row:
            return int(row[0])
        cur = self.conn.execute(
            "INSERT INTO projects(name, path, created_at) VALUES (?, ?, ?)",
            (name, path, _now()),
        )
        return int(cur.lastrowid)

    def save_run(self, result: QaRunResult, *, project_name: str = "default", project_path: str | None = None) -> str:
        with self.conn:
            project_id = self.ensure_project(project_name, project_path)
            self.conn.execute(
                """
            INSERT INTO qa_runs(id, project_id, file_path, file_sha256, profile_id, engine_version,
                                started_at, finished_at, status, score, options_json, summary_json,
                                profile_version, duration_seconds, analyzer_status_json, skipped_analyzers_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status=excluded.status, score=excluded.score, finished_at=excluded.finished_at,
                summary_json=excluded.summary_json, options_json=excluded.options_json,
                profile_version=excluded.profile_version, duration_seconds=excluded.duration_seconds,
                analyzer_status_json=excluded.analyzer_status_json,
                skipped_analyzers_json=excluded.skipped_analyzers_json
            """,
                (
                    result.run_id,
                    project_id,
                    result.file_path,
                    result.file_sha256,
                    result.profile_id,
                    result.engine_version,
                    result.started_at,
                    result.finished_at,
                    result.status.value,
                    result.score,
                    json.dumps(result.options, ensure_ascii=False),
                    json.dumps(result.summary.model_dump(), ensure_ascii=False),
                    result.profile_version,
                    result.duration_seconds,
                    json.dumps(result.analyzer_status, ensure_ascii=False),
                    json.dumps(result.skipped_analyzers, ensure_ascii=False),
                ),
            )
            self.conn.execute("DELETE FROM qa_issues WHERE run_id = ?", (result.run_id,))
            rows = [
                (
                    issue.issue_id,
                    result.run_id,
                    issue.record_id,
                    issue.record_ordinal,
                    issue.analyzer,
                    issue.rule_id,
                    issue.severity.value,
                    issue.category.value,
                    issue.message,
                    issue.original_fragment,
                    issue.suggestion,
                    issue.confidence,
                    issue.autofix_level.value,
                    issue.source,
                    1 if issue.resolved else 0,
                    json.dumps(issue.context, ensure_ascii=False),
                    issue.record_uid,
                    issue.original_text,
                    issue.translated_text,
                    issue.chunk,
                    json.dumps(issue.evidence, ensure_ascii=False),
                )
                for issue in result.issues
            ]
            if rows:
                self.conn.executemany(
                    """
                INSERT INTO qa_issues(id, run_id, record_id, record_ordinal, analyzer, rule_id,
                                      severity, category, message, original_fragment, suggestion,
                                      confidence, autofix_level, source, resolved, context_json,
                                      record_uid, original_text, translated_text, chunk, evidence_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    rows,
                )
        return result.run_id

    def recent_runs(self, limit: int = 20) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM qa_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            )
        )

    def issues_for_run(self, run_id: str) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM qa_issues WHERE run_id = ? ORDER BY severity, record_ordinal", (run_id,)
            )
        )

    def add_user_decision(self, issue_id: str | None, decision: str, note: str = "") -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO user_decisions(issue_id, decision, note, decided_at) VALUES (?, ?, ?, ?)",
                (issue_id, decision, note, _now()),
            )
        return int(cur.lastrowid)

    def add_fix_history(
        self,
        *,
        run_id: str | None,
        record_id: str,
        rule_id: str,
        before_fragment: str,
        after_fragment: str,
        backup_path: str | None,
        status: str,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                """
            INSERT INTO fix_history(run_id, record_id, rule_id, before_fragment, after_fragment,
                                    applied_at, backup_path, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (run_id, record_id, rule_id, before_fragment, after_fragment, _now(), backup_path, status),
            )
        return int(cur.lastrowid)


def default_db_path(root: str | Path = ".") -> Path:
    return Path(root) / "qa_workspace" / "qa.sqlite"
