"""Project lifecycle, version checking, and review-state persistence (DESK-01.05/06)."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mod_translation_qa.core.models import QaRunResult
from mod_translation_qa.services.models import ProjectState, RunSnapshotMeta
from mod_translation_qa.services.safety import sha256_file

_REVIEW_STATE_KEYS = ("view_mode", "rule_filter", "auto_next", "last_record_id")


def compute_project_id(xml_path: Path) -> str:
    norm = str(xml_path.resolve()).casefold().encode("utf-8")
    return f"prj_{hashlib.sha256(norm).hexdigest()[:16]}"


class ProjectService:
    """Manages project open/resume/close, stale-version checks, and UI review state."""

    def __init__(self, xml_path: str | Path, *, profile_id: str = "skyrim", read_only: bool = False) -> None:
        self.xml_path = Path(xml_path).resolve()
        self.profile_id = profile_id
        self.read_only = read_only
        self.state: ProjectState | None = None

    @property
    def backup_dir(self) -> Path:
        return self.xml_path.parent / ".qa_backups"

    @property
    def journal_dir(self) -> Path:
        return self.xml_path.parent / ".qa_journal"

    @property
    def decisions_path(self) -> Path:
        return self.xml_path.parent / ".qa_decisions.json"

    @property
    def review_state_path(self) -> Path:
        return self.xml_path.parent / ".qa_review_state.json"

    def open_project(self, *, last_run_id: str = "") -> ProjectState:
        current_sha = sha256_file(self.xml_path) if self.xml_path.is_file() else ""
        self.state = ProjectState(
            project_id=compute_project_id(self.xml_path),
            xml_path=str(self.xml_path),
            profile_id=self.profile_id,
            file_sha256=current_sha,
            opened_at=datetime.now(timezone.utc).isoformat(),
            read_only=self.read_only,
            last_run_id=last_run_id,
        )
        return self.state

    def resume_project(self, *, last_run_id: str = "") -> tuple[ProjectState, dict[str, Any]]:
        state = self.open_project(last_run_id=last_run_id)
        review_state = self.load_review_state()
        return state, review_state

    def close_project(self) -> None:
        self.state = None

    def check_version(self, result: QaRunResult | None) -> tuple[bool, str, str]:
        report_sha = str(getattr(result, "file_sha256", "") or "") if result is not None else ""
        current_sha = sha256_file(self.xml_path) if self.xml_path.is_file() else ""
        stale = bool(report_sha and current_sha and report_sha != current_sha)
        return stale, report_sha, current_sha

    def snapshot_meta(self, result: QaRunResult) -> RunSnapshotMeta:
        stale, report_sha, _ = self.check_version(result)
        return RunSnapshotMeta(
            run_id=str(getattr(result, "run_id", "") or ""),
            project_id=compute_project_id(self.xml_path),
            file_sha256=report_sha,
            profile_id=str(getattr(result, "profile_id", "") or self.profile_id),
            records_checked=int(getattr(result, "records_checked", 0) or 0),
            issues_total=len(result.issues),
            stale=stale,
            analyzers=tuple(getattr(result, "analyzers_run", ()) or ()),
        )

    def load_review_state(self) -> dict[str, Any]:
        if not self.review_state_path.is_file():
            return {}
        try:
            data = json.loads(self.review_state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save_review_state(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.load_review_state()
        for key in _REVIEW_STATE_KEYS:
            if key in patch:
                cur[key] = patch[key]
        cur["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp = self.review_state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.review_state_path)
        return cur
