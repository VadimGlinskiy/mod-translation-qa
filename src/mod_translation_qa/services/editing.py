"""Transport-agnostic editing, bulk replace, undo, decision, and recheck service (DESK-01.03/04/06)."""
from __future__ import annotations

import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mod_translation_qa.core.models import Issue, sha256_text
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit
from mod_translation_qa.services.models import EditOperation, ServiceError
from mod_translation_qa.services.safety import (
    build_full_replace_edit,
    is_protected_script_record,
    sha256_file,
    verify_expected_sha,
    verify_expected_translation,
)
from mod_translation_qa.storage.decisions import DecisionStore


class EditingService:
    """Thread-safe XML editing and review decision operations without HTTP coupling."""

    def __init__(
        self,
        xml_path: str | Path,
        *,
        profile_id: str = "skyrim",
        read_only: bool = False,
        backup_dir: Path | None = None,
        journal_dir: Path | None = None,
        decisions_path: Path | None = None,
        lock: threading.Lock | None = None,
    ) -> None:
        self.xml_path = Path(xml_path).resolve()
        self.profile_id = profile_id
        self.read_only = read_only
        self.backup_dir = backup_dir or (self.xml_path.parent / ".qa_backups")
        self.journal_dir = journal_dir or (self.xml_path.parent / ".qa_journal")
        self.decisions_path = decisions_path or (self.xml_path.parent / ".qa_decisions.json")
        self.lock = lock or threading.Lock()
        self.operations: dict[str, EditOperation] = {}
        self.allowed_backups: set[Path] = set()
        self.applied_count = 0
        self.rejected_count = 0
        self._recheck_engine: Any = None

    def _find_record(self, record_id: str) -> Any:
        for rec in EetParser().iter_records(self.xml_path):
            if rec.record_id == record_id:
                return rec
        return None

    def get_record(self, record_id: str) -> dict[str, str]:
        if not record_id:
            raise ServiceError("bad_request", "missing id")
        with self.lock:
            rec = self._find_record(record_id)
            if rec is None:
                raise ServiceError("not_found", f"record not found: {record_id}")
            return {
                "record_id": rec.record_id,
                "original": rec.original,
                "translation": rec.translation,
            }

    def _get_recheck_engine(self) -> Any:
        if self._recheck_engine is None:
            from mod_translation_qa.config import QaConfig
            from mod_translation_qa.core.engine import QAEngine

            cfg = QaConfig(language_tool=False)
            self._recheck_engine = QAEngine(self.profile_id or "skyrim", cfg)
        return self._recheck_engine

    def recheck_record(self, record_id: str) -> list[dict[str, str]]:
        """Re-run QA analyzers on the single modified record."""
        try:
            engine = self._get_recheck_engine()
            res = engine.check_file(
                self.xml_path,
                record_ids={record_id},
                only_translated=False,
                progress=False,
            )
            return [
                {
                    "rule_id": issue.rule_id,
                    "severity": issue.severity.value,
                    "message": issue.message,
                }
                for issue in res.issues
            ]
        except Exception:
            return []

    def apply_single_edit(
        self,
        record_id: str,
        after_text: str,
        *,
        expected_text: str | None = None,
        rule_id: str = "live_fix",
        author: str = "user",
        recheck: bool = True,
    ) -> dict[str, Any]:
        if not record_id or not isinstance(after_text, str):
            raise ServiceError("bad_request", "record_id and after_text required")
        if self.read_only:
            raise ServiceError("forbidden", "project is opened in read-only mode")
        with self.lock:
            target_rec = self._find_record(record_id)
            if target_rec is None:
                raise ServiceError("not_found", f"record not found: {record_id}")
            verify_expected_translation(target_rec, expected_text)
            if target_rec.translation == after_text:
                return {
                    "ok": True,
                    "record_id": record_id,
                    "unchanged": True,
                    "recheck_status": "fixed",
                    "remaining_issues": [],
                    "sha256": sha256_file(self.xml_path),
                }
            before_text = target_rec.translation
            sha = sha256_file(self.xml_path)
            edit = build_full_replace_edit(target_rec, after_text, rule_id=rule_id, level="review")
            res = EetWriter().apply(
                self.xml_path,
                [edit],
                expected_file_sha256=sha,
                backup_dir=self.backup_dir,
                journal_dir=self.journal_dir,
                metadata={"source": "modqa_service", "author": author, "record_id": record_id},
            )
            op_id = uuid.uuid4().hex[:12]
            backup_path = Path(res.backup_path).resolve() if res.backup_path else None
            if backup_path is not None:
                self.allowed_backups.add(backup_path)
            op = EditOperation(
                op_id=op_id,
                kind="single",
                edits=[{"record_id": record_id, "before_text": before_text, "after_text": after_text}],
                backup_path=str(backup_path) if backup_path else "",
                journal_path=str(res.journal_path) if res.journal_path else "",
                timestamp=datetime.now(timezone.utc).isoformat(),
                author=author,
            )
            self.operations[op_id] = op
            self.applied_count += 1
            remaining = self.recheck_record(record_id) if recheck else []
            return {
                "ok": True,
                "op_id": op_id,
                "record_id": record_id,
                "recheck_status": "remaining" if remaining else "fixed",
                "remaining_issues": remaining,
                "backup_path": op.backup_path,
                "journal_path": op.journal_path,
                "sha256": sha256_file(self.xml_path),
            }

    def preview_or_apply_bulk_replace(
        self,
        find_text: str,
        replace_text: str,
        *,
        case_sensitive: bool = True,
        dry_run: bool = True,
        scope: str = "all",
        record_ids: list[str] | set[str] | None = None,
        exclude_record_ids: list[str] | set[str] | None = None,
        preview_sha256: str = "",
        author: str = "user",
    ) -> dict[str, Any]:
        if not isinstance(find_text, str) or not find_text or not isinstance(replace_text, str):
            raise ServiceError("bad_request", "find (non-empty) and replace required")
        if not dry_run and self.read_only:
            raise ServiceError("forbidden", "project is opened in read-only mode")
        allowed_ids = (
            {str(x) for x in record_ids}
            if scope == "filtered" and record_ids is not None
            else None
        )
        excluded_ids = {str(x) for x in exclude_record_ids} if exclude_record_ids else set()
        pattern = re.compile(re.escape(find_text), 0 if case_sensitive else re.IGNORECASE)
        with self.lock:
            current_sha = verify_expected_sha(self.xml_path, "" if dry_run else preview_sha256)
            edits: list[TextEdit] = []
            op_edits: list[dict[str, str]] = []
            samples: list[dict[str, str]] = []
            total_occ = 0
            skipped_protected = 0
            excluded_count = 0
            for rec in EetParser().iter_records(self.xml_path):
                if allowed_ids is not None and rec.record_id not in allowed_ids:
                    continue
                trad = rec.translation
                if not trad:
                    continue
                new_trad, n = pattern.subn(lambda _m: replace_text, trad)
                if n <= 0 or new_trad == trad:
                    continue
                if is_protected_script_record(rec):
                    skipped_protected += 1
                    continue
                if rec.record_id in excluded_ids:
                    excluded_count += 1
                    continue
                total_occ += n
                edits.append(build_full_replace_edit(rec, new_trad, rule_id="bulk_replace", level="review"))
                op_edits.append({"record_id": rec.record_id, "before_text": trad, "after_text": new_trad})
                if len(samples) < 8:
                    samples.append({
                        "record_id": rec.record_id,
                        "before": trad.replace("\n", " ")[:110],
                        "after": new_trad.replace("\n", " ")[:110],
                    })
            if dry_run or not edits:
                return {
                    "ok": True,
                    "dry_run": True,
                    "scope": scope,
                    "matched_records": len(edits),
                    "occurrences": total_occ,
                    "skipped_protected": skipped_protected,
                    "excluded_count": excluded_count,
                    "preview_sha256": current_sha,
                    "samples": samples,
                }
            res = EetWriter().apply(
                self.xml_path,
                edits,
                expected_file_sha256=current_sha,
                backup_dir=self.backup_dir,
                journal_dir=self.journal_dir,
                metadata={
                    "source": "modqa_service_bulk",
                    "author": author,
                    "find": find_text,
                    "replace": replace_text,
                    "scope": scope,
                },
            )
            op_id = uuid.uuid4().hex[:12]
            backup_path = Path(res.backup_path).resolve() if res.backup_path else None
            if backup_path is not None:
                self.allowed_backups.add(backup_path)
            op = EditOperation(
                op_id=op_id,
                kind="bulk",
                edits=op_edits,
                backup_path=str(backup_path) if backup_path else "",
                journal_path=str(res.journal_path) if res.journal_path else "",
                timestamp=datetime.now(timezone.utc).isoformat(),
                author=author,
            )
            self.operations[op_id] = op
            self.applied_count += len(edits)
            return {
                "ok": True,
                "dry_run": False,
                "op_id": op_id,
                "applied_records": len(edits),
                "occurrences": total_occ,
                "skipped_protected": skipped_protected,
                "excluded_count": excluded_count,
                "record_ids": [e.record_id for e in edits],
                "backup_path": op.backup_path,
                "journal_path": op.journal_path,
                "sha256": sha256_file(self.xml_path),
            }

    def undo_operation(self, op_id: str) -> dict[str, Any]:
        """Safely revert a single or bulk operation by op_id without clobbering unrelated edits."""
        with self.lock:
            op = self.operations.get(op_id)
            if op is None or op.undone:
                raise ServiceError("not_found", f"operation not found or already undone: {op_id}")
            by_id = {rec.record_id: rec for rec in EetParser().iter_records(self.xml_path)}
            inv_edits: list[TextEdit] = []
            for item in op.edits:
                rec = by_id.get(item["record_id"])
                if rec is None:
                    raise ServiceError("conflict", f"record missing: {item['record_id']}")
                if rec.translation != item["after_text"]:
                    raise ServiceError(
                        "conflict",
                        f"record {item['record_id']} was modified later; undo refused to avoid data loss",
                    )
                inv_edits.append(build_full_replace_edit(rec, item["before_text"], rule_id="undo", level="review"))
            sha = sha256_file(self.xml_path)
            EetWriter().apply(
                self.xml_path,
                inv_edits,
                expected_file_sha256=sha,
                backup_dir=self.backup_dir,
                journal_dir=self.journal_dir,
                metadata={"source": "modqa_service_undo", "op_id": op_id},
            )
            op.undone = True
            self.applied_count = max(0, self.applied_count - len(inv_edits))
            return {
                "ok": True,
                "op_id": op_id,
                "record_ids": [e.record_id for e in inv_edits],
                "sha256": sha256_file(self.xml_path),
            }

    def record_decision(
        self,
        record_id: str,
        rule_id: str,
        *,
        scope: str = "record",
        scope_key: str = "",
        reason: str = "rejected_in_modqa_serve",
        verdict: str = "false_positive",
    ) -> dict[str, Any]:
        if not record_id or not rule_id:
            raise ServiceError("bad_request", "record_id and rule_id required")
        norm_scope = scope if scope in {"record", "project"} else "record"
        with self.lock:
            target_rec = self._find_record(record_id)
            if target_rec is None:
                raise ServiceError("not_found", f"record not found: {record_id}")
            store = DecisionStore(self.decisions_path)
            decision = store.record(
                mod_scope=self.xml_path.stem,
                record_uid=target_rec.record_id,
                rule_id=rule_id,
                rule_version="1",
                translation_text=target_rec.translation,
                verdict=verdict,  # type: ignore[arg-type]
                reason=reason,
                scope=norm_scope,  # type: ignore[arg-type]
                scope_key=scope_key,
                original_text=target_rec.original,
            )
            self.rejected_count += 1
            return {
                "ok": True,
                "decisions_path": str(self.decisions_path),
                "scope": decision.scope,
                "record_id": record_id,
                "rule_id": rule_id,
            }

    @staticmethod
    def filter_suppressed_issues(xml_path: Path, issues: list[Issue]) -> tuple[list[Issue], int]:
        """Suppress issues matched by active false_positive decisions in .qa_decisions.json."""
        decisions_path = xml_path.parent / ".qa_decisions.json"
        if not decisions_path.is_file():
            return issues, 0
        saved = [
            d for d in DecisionStore(decisions_path)._load_all()
            if d.mod_scope == xml_path.stem and d.verdict == "false_positive"
        ]
        if not saved:
            return issues, 0
        kept: list[Issue] = []
        suppressed = 0
        for issue in issues:
            matched = False
            for d in saved:
                if d.rule_id != issue.rule_id:
                    continue
                if d.scope == "project":
                    matched = True
                    break
                if d.record_uid == issue.record_id:
                    if not d.translation_sha256 or d.translation_sha256 == sha256_text(issue.translated_text or ""):
                        matched = True
                        break
            if matched:
                suppressed += 1
            else:
                kept.append(issue)
        return kept, suppressed
