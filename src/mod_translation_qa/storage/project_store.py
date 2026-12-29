"""SQLite-backed desktop project, edit operation history, reconciliation, and write lock (DESK-03)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mod_translation_qa.storage.database import init_db, open_db

_SERVICE_DIR_NAMES = frozenset({".qa_backups", ".qa_journal"})
_SERVICE_SUFFIXES = (".tmp", ".bak")
_SERVICE_FILENAMES = frozenset({".qa_decisions.json", ".qa_review_state.json", ".modqa_write.lock"})


def default_projects_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "ModQA" / "projects"
    return Path.home() / ".local" / "share" / "modqa" / "projects"


def is_service_copy(path: str | Path) -> bool:
    """Exclude backups, journals, temp files, and QA metadata from XML discovery (DESK-03.01)."""
    p = Path(path)
    if p.name in _SERVICE_FILENAMES:
        return True
    if any(part in _SERVICE_DIR_NAMES for part in p.parts):
        return True
    return p.name.endswith(_SERVICE_SUFFIXES)


class FileWriteLock:
    """Cooperative cross-process exclusive lock file for coordinating CLI, serve, and worker writes."""

    def __init__(self, target_xml: str | Path, *, timeout_sec: float = 5.0) -> None:
        p = Path(target_xml).resolve()
        self.lock_path = p.parent / ".modqa_write.lock"
        self.timeout_sec = timeout_sec
        self._fd: int | None = None

    def __enter__(self) -> FileWriteLock:
        deadline = time.monotonic() + self.timeout_sec
        while True:
            try:
                self._fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                os.write(self._fd, f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}\n".encode("utf-8"))
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Could not acquire write lock: {self.lock_path}")
                time.sleep(0.05)

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
        try:
            self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass


class ProjectStore:
    """Persists project metadata, edit history (Undo/Redo), reconciliation, and UI state in SQLite."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        init_db(self.db_path)

    def upsert_project(
        self,
        *,
        project_id: str,
        xml_path: str,
        profile_id: str,
        last_sha256: str = "",
        analyzers: list[str] | None = None,
        context_sources: list[dict[str, Any]] | None = None,
        settings: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        conn = open_db(self.db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO desktop_projects(
                        project_id, xml_path, profile_id, last_sha256,
                        analyzers_json, context_sources_json, settings_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id) DO UPDATE SET
                        xml_path = excluded.xml_path,
                        profile_id = excluded.profile_id,
                        last_sha256 = excluded.last_sha256,
                        analyzers_json = excluded.analyzers_json,
                        context_sources_json = excluded.context_sources_json,
                        settings_json = excluded.settings_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        project_id,
                        xml_path,
                        profile_id,
                        last_sha256,
                        json.dumps(analyzers or [], ensure_ascii=False),
                        json.dumps(context_sources or [], ensure_ascii=False),
                        json.dumps(settings or {}, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
        finally:
            conn.close()

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        conn = open_db(self.db_path)
        try:
            row = conn.execute("SELECT * FROM desktop_projects WHERE project_id = ?", (project_id,)).fetchone()
            if row is None:
                return None
            return {
                "project_id": row["project_id"],
                "xml_path": row["xml_path"],
                "profile_id": row["profile_id"],
                "last_sha256": row["last_sha256"],
                "analyzers": json.loads(row["analyzers_json"]),
                "context_sources": json.loads(row["context_sources_json"]),
                "settings": json.loads(row["settings_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        finally:
            conn.close()

    def record_operation(
        self,
        *,
        op_id: str,
        project_id: str,
        kind: str,
        edits: list[dict[str, str]],
        before_file_sha256: str,
        after_file_sha256: str = "",
        batch_id: str = "",
        author: str = "user",
        backup_path: str = "",
        journal_path: str = "",
        status: str = "prepared",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        conn = open_db(self.db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO edit_operations(
                        op_id, project_id, batch_id, kind, author, edits_json,
                        before_file_sha256, after_file_sha256, backup_path, journal_path, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        op_id,
                        project_id,
                        batch_id,
                        kind,
                        author,
                        json.dumps(edits, ensure_ascii=False),
                        before_file_sha256,
                        after_file_sha256,
                        backup_path,
                        journal_path,
                        status,
                        now,
                    ),
                )
        finally:
            conn.close()

    def mark_operation_status(self, op_id: str, status: str, *, after_file_sha256: str | None = None) -> None:
        conn = open_db(self.db_path)
        try:
            with conn:
                if after_file_sha256 is not None:
                    conn.execute(
                        "UPDATE edit_operations SET status = ?, after_file_sha256 = ? WHERE op_id = ?",
                        (status, after_file_sha256, op_id),
                    )
                else:
                    conn.execute("UPDATE edit_operations SET status = ? WHERE op_id = ?", (status, op_id))
        finally:
            conn.close()

    def list_operations(self, project_id: str) -> list[dict[str, Any]]:
        conn = open_db(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM edit_operations WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            return [
                {
                    "op_id": r["op_id"],
                    "project_id": r["project_id"],
                    "batch_id": r["batch_id"],
                    "kind": r["kind"],
                    "author": r["author"],
                    "edits": json.loads(r["edits_json"]),
                    "before_file_sha256": r["before_file_sha256"],
                    "after_file_sha256": r["after_file_sha256"],
                    "backup_path": r["backup_path"],
                    "journal_path": r["journal_path"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def reconcile_interrupted_operations(self, project_id: str, current_file_sha256: str) -> list[dict[str, str]]:
        """Resolve operations left in 'prepared' state after a crash (DESK-03.10)."""
        reconciled: list[dict[str, str]] = []
        conn = open_db(self.db_path)
        try:
            rows = conn.execute(
                "SELECT op_id, before_file_sha256, after_file_sha256 FROM edit_operations "
                "WHERE project_id = ? AND status = 'prepared'",
                (project_id,),
            ).fetchall()
            with conn:
                for row in rows:
                    if row["after_file_sha256"] and current_file_sha256 == row["after_file_sha256"]:
                        new_status = "applied"
                    elif current_file_sha256 == row["before_file_sha256"]:
                        new_status = "rolled_back"
                    else:
                        new_status = "conflict"
                    conn.execute(
                        "UPDATE edit_operations SET status = ? WHERE op_id = ?",
                        (new_status, row["op_id"]),
                    )
                    reconciled.append({"op_id": row["op_id"], "status": new_status})
        finally:
            conn.close()
        return reconciled

    def save_ui_state(
        self,
        project_id: str,
        *,
        drafts: dict[str, str] | None = None,
        deferred: list[str] | None = None,
        filters: dict[str, Any] | None = None,
        view_mode: str = "list",
        last_record_id: str = "",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        conn = open_db(self.db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO project_ui_state(
                        project_id, drafts_json, deferred_json, filters_json,
                        view_mode, last_record_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id) DO UPDATE SET
                        drafts_json = excluded.drafts_json,
                        deferred_json = excluded.deferred_json,
                        filters_json = excluded.filters_json,
                        view_mode = excluded.view_mode,
                        last_record_id = excluded.last_record_id,
                        updated_at = excluded.updated_at
                    """,
                    (
                        project_id,
                        json.dumps(drafts or {}, ensure_ascii=False),
                        json.dumps(deferred or [], ensure_ascii=False),
                        json.dumps(filters or {}, ensure_ascii=False),
                        view_mode,
                        last_record_id,
                        now,
                    ),
                )
        finally:
            conn.close()

    def load_ui_state(self, project_id: str) -> dict[str, Any]:
        conn = open_db(self.db_path)
        try:
            row = conn.execute("SELECT * FROM project_ui_state WHERE project_id = ?", (project_id,)).fetchone()
            if row is None:
                return {}
            return {
                "drafts": json.loads(row["drafts_json"]),
                "deferred": json.loads(row["deferred_json"]),
                "filters": json.loads(row["filters_json"]),
                "view_mode": row["view_mode"],
                "last_record_id": row["last_record_id"],
                "updated_at": row["updated_at"],
            }
        finally:
            conn.close()


def match_project_for_renamed_export(
    candidates: list[dict[str, Any]],
    *,
    profile_id: str,
    record_ids: set[str],
    min_overlap: float = 0.8,
) -> dict[str, Any]:
    """Match a renamed XML export against existing projects by game profile and record keys (DESK-03.13)."""
    if not record_ids:
        return {"status": "none", "project_id": None, "matches": []}
    matched: list[dict[str, Any]] = []
    for cand in candidates:
        if str(cand.get("profile_id") or "") != profile_id:
            continue
        cand_ids = set(cand.get("record_ids") or ())
        if not cand_ids:
            continue
        common = len(record_ids & cand_ids)
        overlap = common / max(1, min(len(record_ids), len(cand_ids)))
        if overlap >= min_overlap:
            matched.append({
                "project_id": cand["project_id"],
                "overlap": round(overlap, 4),
                "shared_records": common,
            })
    matched.sort(key=lambda m: (-m["overlap"], -m["shared_records"]))
    if len(matched) == 1:
        return {"status": "matched", "project_id": matched[0]["project_id"], "matches": matched}
    if len(matched) > 1:
        return {"status": "ambiguous", "project_id": None, "matches": matched}
    return {"status": "none", "project_id": None, "matches": []}


def transfer_valid_decisions(
    decisions: list[dict[str, Any]],
    *,
    new_mod_scope: str,
    valid_record_translations: dict[str, str],
) -> tuple[list[dict[str, Any]], int]:
    """Carry over only decisions whose record_uid and translation_sha256 still match."""
    from mod_translation_qa.core.models import sha256_text

    transferred: list[dict[str, Any]] = []
    skipped = 0
    for d in decisions:
        scope = str(d.get("scope") or "record")
        if scope == "project":
            copied = dict(d)
            copied["mod_scope"] = new_mod_scope
            transferred.append(copied)
            continue
        rec_uid = str(d.get("record_uid") or "")
        if rec_uid not in valid_record_translations:
            skipped += 1
            continue
        expected_sha = str(d.get("translation_sha256") or "")
        actual_sha = sha256_text(valid_record_translations[rec_uid])
        if expected_sha and expected_sha != actual_sha:
            skipped += 1
            continue
        copied = dict(d)
        copied["mod_scope"] = new_mod_scope
        transferred.append(copied)
    return transferred, skipped
