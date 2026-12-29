"""Versioned domain models shared across CLI, serve, and Tauri worker adapters."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

SCHEMA_VERSION = "1.0"
ErrorCode = Literal["bad_request", "not_found", "conflict", "forbidden"]


class ServiceError(RuntimeError):
    """Structured domain error mapped to HTTP status or worker error codes by adapters."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message


@dataclass(slots=True)
class ProjectState:
    project_id: str
    xml_path: str
    profile_id: str
    file_sha256: str
    opened_at: str
    read_only: bool = False
    last_run_id: str = ""
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project_id": self.project_id,
            "xml_path": self.xml_path,
            "profile_id": self.profile_id,
            "file_sha256": self.file_sha256,
            "read_only": self.read_only,
            "last_run_id": self.last_run_id,
            "opened_at": self.opened_at,
        }


@dataclass(frozen=True, slots=True)
class RunSnapshotMeta:
    run_id: str
    project_id: str
    file_sha256: str
    profile_id: str
    records_checked: int
    issues_total: int
    stale: bool = False
    analyzers: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "project_id": self.project_id,
            "file_sha256": self.file_sha256,
            "profile_id": self.profile_id,
            "analyzers": list(self.analyzers),
            "records_checked": self.records_checked,
            "issues_total": self.issues_total,
            "stale": self.stale,
        }


@dataclass(slots=True)
class EditOperation:
    op_id: str
    kind: Literal["single", "bulk"]
    edits: list[dict[str, str]]
    backup_path: str
    timestamp: str
    undone: bool = False
    author: str = "user"
    journal_path: str = ""
    schema_version: str = SCHEMA_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "op_id": self.op_id,
            "kind": self.kind,
            "edits": self.edits,
            "backup_path": self.backup_path,
            "journal_path": self.journal_path,
            "timestamp": self.timestamp,
            "undone": self.undone,
            "author": self.author,
            "metadata": self.metadata,
        }
