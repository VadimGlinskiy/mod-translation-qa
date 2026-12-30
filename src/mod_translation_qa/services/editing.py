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
        self._run_config: dict[str, Any] = {
            "analyzers": None,
            "language_tool": False,
            "only_translated": False,
            "context": None,
            "bdd_path": "",
        }
        self._bulk_previews: dict[str, dict[str, Any]] = {}
        self._record_index: dict[str, Any] | None = None
        self._record_index_sha: str = ""

    def invalidate_record_index(self) -> None:
        self._record_index = None
        self._record_index_sha = ""

    def _ensure_record_index(self) -> dict[str, Any]:
        """Build or reuse in-memory record_id index for the current XML revision (AUD-11)."""
        cur_sha = sha256_file(self.xml_path)
        if self._record_index is not None and self._record_index_sha == cur_sha:
            return self._record_index
        idx: dict[str, Any] = {}
        for rec in EetParser().iter_records(self.xml_path):
            # Keep first occurrence for record_id compatibility while scanning once.
            if rec.record_id not in idx:
                idx[rec.record_id] = rec
        self._record_index = idx
        self._record_index_sha = cur_sha
        return idx

    def configure_recheck(
        self,
        *,
        analyzers: set[str] | list[str] | None = None,
        language_tool: bool = False,
        only_translated: bool = False,
        context: Any = None,
        bdd_path: str = "",
    ) -> None:
        """Store the active run configuration snapshot for consistent rechecks (AUD-03)."""
        norm_analyzers = (
            {str(a) for a in analyzers}
            if analyzers is not None
            else None
        )
        new_cfg = {
            "analyzers": norm_analyzers,
            "language_tool": bool(language_tool),
            "only_translated": bool(only_translated),
            "context": context,
            "bdd_path": str(bdd_path or ""),
        }
        if (
            new_cfg["language_tool"] != self._run_config["language_tool"]
            or new_cfg["bdd_path"] != self._run_config["bdd_path"]
        ):
            self._recheck_engine = None
        self._run_config = new_cfg

    def _find_record(self, record_id: str) -> Any:
        return self._ensure_record_index().get(record_id)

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

            cfg = QaConfig(language_tool=bool(self._run_config.get("language_tool", False)))
            self._recheck_engine = QAEngine(self.profile_id or "skyrim", cfg)
        return self._recheck_engine

    def recheck_record_detailed(self, record_id: str) -> dict[str, Any]:
        """Re-run QA analyzers on a single record preserving run configuration (AUD-02/AUD-03)."""
        from mod_translation_qa.core.registry import ANALYZER_ORDER

        try:
            engine = self._get_recheck_engine()
            selected = self._run_config.get("analyzers")
            kwargs: dict[str, Any] = {
                "record_ids": {record_id},
                "only_translated": False,
                "progress": False,
            }
            if selected is not None:
                kwargs["analyzers"] = selected
            if self._run_config.get("context") is not None:
                kwargs["context"] = self._run_config["context"]
            res = engine.check_file(self.xml_path, **kwargs)
            issues = [
                {
                    "rule_id": issue.rule_id,
                    "severity": issue.severity.value,
                    "category": issue.category.value,
                    "analyzer": issue.analyzer,
                    "message": issue.message,
                    "original_fragment": issue.original_fragment,
                    "suggestion": issue.suggestion,
                    "original_text": issue.original_text,
                    "translated_text": issue.translated_text,
                    "record_uid": issue.record_uid,
                    "record_ordinal": issue.record_ordinal,
                    "confidence": issue.confidence,
                    "source": issue.source,
                    "evidence": list(issue.evidence or []),
                    "context": dict(issue.context or {}),
                }
                for issue in res.issues
            ]
            analyzer_status = dict(getattr(res, "analyzer_status", {}) or {})
            expected_set = set(selected) if selected is not None else set(ANALYZER_ORDER)
            skipped_analyzers = sorted(
                name for name in expected_set
                if analyzer_status.get(name) in {"unavailable", "error", "skipped"}
            )
            incomplete = bool(skipped_analyzers) or bool(getattr(res, "analyzer_errors", None))
            status = "incomplete" if incomplete else ("remaining" if issues else "fixed")
            return {
                "verification_complete": not incomplete,
                "recheck_status": status,
                "remaining_issues": issues,
                "skipped_analyzers": skipped_analyzers,
                "analyzer_status": analyzer_status,
                "recheck_error": (
                    f"Неполная проверка: {', '.join(skipped_analyzers)}" if incomplete else ""
                ),
            }
        except Exception as exc:
            return {
                "verification_complete": False,
                "recheck_status": "failed",
                "remaining_issues": None,
                "skipped_analyzers": [],
                "analyzer_status": {},
                "recheck_error": f"{type(exc).__name__}: {exc}",
            }

    def recheck_record(self, record_id: str) -> list[dict[str, str]]:
        """Legacy helper: return remaining issues list (raises ServiceError on failure)."""
        detail = self.recheck_record_detailed(record_id)
        if detail["recheck_status"] == "failed":
            raise ServiceError("internal", detail["recheck_error"] or "recheck failed")
        return list(detail["remaining_issues"] or [])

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
                    "saved": False,
                    "verification_complete": False,
                    "recheck_status": "unchanged",
                    "remaining_issues": None,
                    "skipped_analyzers": [],
                    "recheck_error": "",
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
            self.invalidate_record_index()
            if recheck:
                detail = self.recheck_record_detailed(record_id)
            else:
                detail = {
                    "verification_complete": False,
                    "recheck_status": "skipped",
                    "remaining_issues": None,
                    "skipped_analyzers": [],
                    "analyzer_status": {},
                    "recheck_error": "",
                }
            return {
                "ok": True,
                "saved": True,
                "unchanged": False,
                "op_id": op_id,
                "record_id": record_id,
                "verification_complete": detail["verification_complete"],
                "recheck_status": detail["recheck_status"],
                "remaining_issues": detail["remaining_issues"],
                "skipped_analyzers": detail["skipped_analyzers"],
                "analyzer_status": detail["analyzer_status"],
                "recheck_error": detail["recheck_error"],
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
        preview_id: str = "",
        author: str = "user",
    ) -> dict[str, Any]:
        if not isinstance(find_text, str) or not find_text or not isinstance(replace_text, str):
            raise ServiceError("bad_request", "find (non-empty) and replace required")
        if not dry_run and self.read_only:
            raise ServiceError("forbidden", "project is opened in read-only mode")
        if scope == "filtered" and record_ids is not None and len(record_ids) == 0:
            allowed_ids: set[str] | None = set()
        elif scope == "filtered" and record_ids is not None:
            allowed_ids = {str(x) for x in record_ids}
        elif scope == "filtered":
            allowed_ids = set()
        else:
            allowed_ids = None
        excluded_ids = {str(x) for x in exclude_record_ids} if exclude_record_ids else set()
        pattern = re.compile(re.escape(find_text), 0 if case_sensitive else re.IGNORECASE)
        with self.lock:
            current_sha = verify_expected_sha(self.xml_path, "" if dry_run else preview_sha256)
            if not dry_run:
                if not preview_id:
                    raise ServiceError(
                        "conflict",
                        "Требуется актуальный предпросмотр (preview_id). Повторите «Предпросмотр».",
                    )
                prev = self._bulk_previews.get(preview_id)
                if prev is None:
                    raise ServiceError(
                        "conflict",
                        "Предпросмотр устарел или уже применён. Повторите «Предпросмотр».",
                    )
                if (
                    prev["xml_sha256"] != current_sha
                    or prev["find_text"] != find_text
                    or prev["replace_text"] != replace_text
                    or prev["case_sensitive"] != bool(case_sensitive)
                    or prev["scope"] != scope
                    or prev["excluded_ids"] != excluded_ids
                ):
                    raise ServiceError(
                        "conflict",
                        "Параметры замены или файл изменились после предпросмотра. Повторите «Предпросмотр».",
                    )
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
            if dry_run:
                new_preview_id = uuid.uuid4().hex[:12]
                matched_ids = [e.record_id for e in edits]
                self._bulk_previews[new_preview_id] = {
                    "xml_sha256": current_sha,
                    "find_text": find_text,
                    "replace_text": replace_text,
                    "case_sensitive": bool(case_sensitive),
                    "scope": scope,
                    "record_ids": matched_ids,
                    "excluded_ids": set(excluded_ids),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                return {
                    "ok": True,
                    "dry_run": True,
                    "preview_id": new_preview_id,
                    "scope": scope,
                    "matched_records": len(edits),
                    "occurrences": total_occ,
                    "skipped_protected": skipped_protected,
                    "excluded_count": excluded_count,
                    "preview_sha256": current_sha,
                    "record_ids": matched_ids,
                    "samples": samples,
                }
            # Consume preview_id so replay cannot apply twice (AUD-07)
            prev = self._bulk_previews.pop(preview_id)
            if [e.record_id for e in edits] != prev["record_ids"]:
                raise ServiceError(
                    "conflict",
                    "Состав совпадающих записей изменился после предпросмотра. Повторите «Предпросмотр».",
                )
            if not edits:
                return {
                    "ok": True,
                    "dry_run": False,
                    "applied_records": 0,
                    "occurrences": 0,
                    "skipped_protected": skipped_protected,
                    "excluded_count": excluded_count,
                    "record_ids": [],
                    "sha256": current_sha,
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
            self.invalidate_record_index()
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
        if self.read_only:
            raise ServiceError("forbidden", "project is opened in read-only mode")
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
            self.invalidate_record_index()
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
