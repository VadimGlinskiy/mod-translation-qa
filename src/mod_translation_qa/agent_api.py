from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.autofix.validator import validate as validate_fix_proposal
from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import (
    AutofixLevel,
    FixProposal,
    Issue,
    QaRunResult,
    Severity,
    sha256_bytes,
    sha256_text,
)
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit

_PATCH_CHECK_ANALYZERS = {"technical", "morphology", "terminology"}


class AgentPatchError(ValueError):
    """An agent-supplied patch is invalid or no longer applies to the source file."""


class AgentPatchEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    before: str
    after: str

    @model_validator(mode="after")
    def _validate_span(self) -> AgentPatchEdit:
        if self.end < self.start:
            raise ValueError("edit end must be greater than or equal to start")
        if self.before == self.after:
            raise ValueError("edit does not change text")
        return self


class AgentPatchChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_ordinal: int = Field(ge=0)
    record_id: str = Field(min_length=1)
    translation_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    edits: list[AgentPatchEdit] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_edits(self) -> AgentPatchChange:
        ordered = sorted(self.edits, key=lambda edit: (edit.start, edit.end))
        for previous, current in zip(ordered, ordered[1:]):
            if current.start < previous.end or (
                current.start == previous.start == previous.end == current.end
            ):
                raise ValueError("edits in one record must not overlap")
        return self


class AgentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    file_path: str = Field(min_length=1)
    file_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    changes: list[AgentPatchChange] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_records(self) -> AgentPatch:
        ordinals = [change.record_ordinal for change in self.changes]
        if len(set(ordinals)) != len(ordinals):
            raise ValueError("each record ordinal may appear only once")
        return self


def agent_issue_id(issue: Issue, file_sha256: str) -> str:
    """Build a stable issue handle that becomes stale when the source XML changes."""
    parts = (
        file_sha256.casefold(),
        _path_key(issue.file_path),
        issue.record_uid or issue.record_id,
        issue.analyzer,
        issue.rule_id,
        str(issue.fragment_start),
        str(issue.fragment_end),
        issue.original_fragment,
    )
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"qai_{digest}"


def compact_issue(issue: Issue, file_sha256: str) -> dict[str, Any]:
    return {
        "id": agent_issue_id(issue, file_sha256),
        "file_path": issue.file_path,
        "record": {
            "id": issue.record_id,
            "uid": issue.record_uid,
            "ordinal": issue.record_ordinal,
            "chunk": issue.chunk,
        },
        "severity": issue.severity.value,
        "category": issue.category.value,
        "analyzer": issue.analyzer,
        "rule_id": issue.rule_id,
        "message": issue.message,
        "confidence": issue.confidence,
        "autofix_level": issue.autofix_level.value,
        "original_fragment": issue.original_fragment,
        "suggestion": issue.suggestion,
        "source": issue.source,
        "evidence": issue.evidence[:8],
    }


_SEVERITY_RANK = {
    Severity.CRITICAL: 4,
    Severity.ERROR: 3,
    Severity.WARNING: 2,
    Severity.INFO: 1,
}


def group_issues_by_defect(issues: list[Issue], file_hashes: dict[str, str], default_sha: str) -> list[dict[str, Any]]:
    """Group multiple signals targeting the same defect span while keeping independent defects separate (X08)."""
    groups: list[dict[str, Any]] = []
    for issue in issues:
        f_sha = file_hashes.get(_path_key(issue.file_path or ""), default_sha)
        span = (
            (issue.fragment_start, issue.fragment_end)
            if issue.fragment_start is not None and issue.fragment_end is not None
            else None
        )
        matched = None
        for grp in groups:
            if grp["record_uid"] != issue.record_uid or grp["file_path"] != issue.file_path:
                continue
            g_span = grp["_span"]
            if span is not None and g_span is not None:
                if span[0] < g_span[1] and g_span[0] < span[1]:
                    matched = grp
                    break
            elif span is None and g_span is None and issue.original_fragment and issue.original_fragment == grp["_frag"]:
                matched = grp
                break
        sig = compact_issue(issue, f_sha)
        if matched is None:
            groups.append({
                "defect_id": sig["id"],
                "file_path": issue.file_path,
                "record_id": issue.record_id,
                "record_uid": issue.record_uid,
                "record_ordinal": issue.record_ordinal,
                "severity": issue.severity.value,
                "rules": [issue.rule_id],
                "signals": [sig],
                "_span": span,
                "_frag": issue.original_fragment,
            })
        else:
            matched["signals"].append(sig)
            if issue.rule_id not in matched["rules"]:
                matched["rules"].append(issue.rule_id)
            if _SEVERITY_RANK.get(issue.severity, 0) > _SEVERITY_RANK.get(Severity(matched["severity"]), 0):
                matched["severity"] = issue.severity.value
            if span is not None and matched["_span"] is not None:
                matched["_span"] = (min(matched["_span"][0], span[0]), max(matched["_span"][1], span[1]))
    for grp in groups:
        grp.pop("_span", None)
        grp.pop("_frag", None)
    return groups


def summary_payload(result: QaRunResult, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    file_hashes: dict[str, str] = {}
    for file_path in result.files or [result.file_path]:
        path = Path(file_path)
        try:
            file_hashes[_path_key(path)] = sha256_bytes(path.read_bytes())
        except OSError:
            continue
    start = max(0, offset)
    page_slice = result.issues[start : start + limit]
    issues = [
        compact_issue(
            issue,
            file_hashes.get(_path_key(issue.file_path or result.file_path), result.file_sha256),
        )
        for issue in page_slice
    ]
    defect_groups = group_issues_by_defect(result.issues, file_hashes, result.file_sha256)
    next_offset = start + len(issues) if (start + len(issues)) < len(result.issues) else None
    return {
        "schema_version": "1.0",
        "kind": "qa_agent_summary",
        "run_id": result.run_id,
        "profile": {"id": result.profile_id, "version": result.profile_version},
        "files": result.files or [result.file_path],
        "file_sha256": result.file_sha256,
        "status": result.status.value,
        "score": result.score,
        "counts": result.summary.model_dump(mode="json"),
        "coverage": result.coverage,
        "analyzers": {
            "status": result.analyzer_status,
            "skipped": result.skipped_analyzers,
            "errors": result.analyzer_errors,
        },
        "context": {
            "files": [
                {"name": item.file_name, "kind": item.kind, "sha256": item.sha256}
                for item in result.context_files[:30]
            ],
            "warnings": result.context_warnings[:30],
            "conflicts": len(result.context_conflicts),
        },
        "issue_count": len(result.issues),
        "unique_defect_count": len(defect_groups),
        "page": {"offset": start, "limit": limit, "returned": len(issues), "next_offset": next_offset},
        "issues": issues,
        "defect_groups": defect_groups[start : start + limit],
        "issues_omitted": max(0, len(result.issues) - (start + len(issues))),
    }


def default_agent_cache_dir() -> Path:
    return Path(tempfile.gettempdir()) / "modqa_agent_runs"


def save_run_snapshot(result: QaRunResult, cache_dir: str | Path | None = None) -> Path:
    """Persist a QaRunResult snapshot by run_id so agent summary/issue don't re-run analyzers (Q06)."""
    root = Path(cache_dir) if cache_dir is not None else default_agent_cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{result.run_id}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(result.model_dump_json(), encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_run_snapshot(run_id: str, cache_dir: str | Path | None = None) -> QaRunResult:
    """Load a previously saved QaRunResult snapshot by run_id without re-running analyzers (Q06)."""
    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise AgentPatchError(f"invalid run_id: {run_id!r}")
    root = Path(cache_dir) if cache_dir is not None else default_agent_cache_dir()
    target = root / f"{run_id}.json"
    if not target.is_file():
        raise AgentPatchError(f"saved run snapshot not found for run_id {run_id!r}")
    return QaRunResult.model_validate_json(target.read_text(encoding="utf-8"))


def snapshot_is_stale(result: QaRunResult, file_path: str | Path | None = None) -> bool:
    """Return True if the target XML bytes changed since the saved snapshot was recorded."""
    target = Path(file_path) if file_path is not None else Path(result.file_path)
    if not target.is_file():
        return True
    try:
        return sha256_bytes(target.read_bytes()) != result.file_sha256
    except OSError:
        return True


def _clip(value: Any, max_chars: int, *, depth: int = 0) -> Any:
    if isinstance(value, str):
        if len(value) <= max_chars:
            return value
        return {"text": value[:max_chars], "truncated": True, "length": len(value)}
    if isinstance(value, list):
        return [_clip(item, max_chars, depth=depth + 1) for item in value[:12]]
    if isinstance(value, dict):
        if depth >= 4:
            return {"truncated": True}
        return {str(key): _clip(item, max_chars, depth=depth + 1) for key, item in list(value.items())[:24]}
    return value


def issue_payload(
    issue: Issue,
    *,
    file_sha256: str,
    file_path: str | Path,
    record_context: dict[str, Any] | None = None,
    max_context_chars: int = 8_000,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "kind": "qa_agent_issue",
        "file_path": str(Path(file_path).resolve()),
        "file_sha256": file_sha256,
        "issue": compact_issue(issue, file_sha256),
        "original_text": _clip(issue.original_text, max_context_chars),
        "translated_text": _clip(issue.translated_text, max_context_chars),
        "context": _clip(issue.context, min(max_context_chars, 1_000)),
    }
    if record_context is not None:
        full_translation = str(record_context.get("translation", ""))
        start = issue.fragment_start
        end = issue.fragment_end
        if start is None or end is None:
            start, end = 0, len(full_translation)
        before = full_translation[start:end] if 0 <= start <= end <= len(full_translation) else ""
        payload["record"] = {
            "locator": record_context.get("locator"),
            "ordinal": record_context.get("ordinal"),
            "status": record_context.get("status"),
            "speaker": record_context.get("speaker"),
            "quest": record_context.get("quest"),
            "original": _clip(str(record_context.get("original", "")), max_context_chars),
            "translation": _clip(full_translation, max_context_chars),
            "previous": _clip(record_context.get("previous"), 600),
            "next": _clip(record_context.get("next"), 600),
            "same_group": record_context.get("same_group", False),
            "context_order_reliable": record_context.get("context_order_reliable", False),
            "glossary_matches": record_context.get("glossary_matches", [])[:20],
        }
        if (
            issue.suggestion is not None
            and issue.fragment_start is not None
            and issue.fragment_end is not None
            and len(full_translation) <= max_context_chars
            and 0 <= start <= end <= len(full_translation)
        ):
            payload["patch_template"] = {
                "schema_version": "1.0",
                "file_path": str(Path(file_path).resolve()),
                "file_sha256": file_sha256,
                "changes": [
                    {
                        "record_ordinal": issue.record_ordinal,
                        "record_id": issue.record_id,
                        "translation_sha256": sha256_text(full_translation),
                        "edits": [
                            {
                                "start": start,
                                "end": end,
                                "before": before,
                                "after": issue.suggestion,
                            }
                        ],
                    }
                ],
            }
    return payload


def _blocking_signatures(result: QaRunResult, record_ids: set[str]) -> Counter[tuple[str, str, str, str, str]]:
    return Counter(
        (
            issue.record_uid or issue.record_id,
            issue.analyzer,
            issue.rule_id,
            issue.severity.value,
            issue.original_fragment,
        )
        for issue in result.issues
        if issue.record_id in record_ids and issue.severity in {Severity.ERROR, Severity.CRITICAL}
    )


def _new_blockers(before: QaRunResult, after: QaRunResult, record_ids: set[str]) -> list[dict[str, str]]:
    added = _blocking_signatures(after, record_ids) - _blocking_signatures(before, record_ids)
    result: list[dict[str, str]] = []
    for (record_uid, analyzer, rule_id, severity, fragment), count in added.items():
        result.extend(
            {
                "record_uid": record_uid,
                "analyzer": analyzer,
                "rule_id": rule_id,
                "severity": severity,
                "count": str(count),
                "fragment": fragment[:160],
            }
            for _ in range(count)
        )
    return result


def _load_patch(path: str | Path) -> AgentPatch:
    patch_path = Path(path)
    try:
        data = json.loads(patch_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgentPatchError(f"cannot read patch JSON: {exc}") from exc
    try:
        return AgentPatch.model_validate(data)
    except Exception as exc:
        raise AgentPatchError(f"patch schema is invalid: {exc}") from exc


def _path_key(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def _load_target_records(qa: QAEngine, path: Path, patch: AgentPatch):
    parser = EetParser(
        max_file_bytes=qa.config.max_file_bytes,
        max_field_chars=qa.config.max_field_chars,
    )
    document = parser.open(path)
    by_ordinal = {change.record_ordinal: change for change in patch.changes}
    records = {}
    for record in document.iter_records():
        if record.ordinal not in by_ordinal:
            continue
        change = by_ordinal[record.ordinal]
        if record.record_id != change.record_id:
            raise AgentPatchError(
                f"record id mismatch at ordinal {record.ordinal}: expected {change.record_id!r}, got {record.record_id!r}"
            )
        if sha256_text(record.translation).casefold() != change.translation_sha256.casefold():
            raise AgentPatchError(f"translation changed for {record.record_id}; request fresh issue context")
        records[record.ordinal] = record
    missing = set(by_ordinal) - records.keys()
    if missing:
        raise AgentPatchError(f"record ordinals not found: {sorted(missing)}")
    return document, records


def _prepare_edits(qa: QAEngine, patch: AgentPatch, records: dict[int, Any]) -> list[TextEdit]:
    edits: list[TextEdit] = []
    for change in patch.changes:
        record = records[change.record_ordinal]
        translated = record.translation
        final_text = translated
        ordered = sorted(change.edits, key=lambda item: (item.start, item.end))
        for edit in ordered:
            if edit.end > len(translated):
                raise AgentPatchError(f"edit span is outside {record.record_id}")
            if translated[edit.start : edit.end] != edit.before:
                raise AgentPatchError(f"edit text no longer matches at {record.record_id}:{edit.start}")
            proposal_after = translated[:edit.start] + edit.after + translated[edit.end:]
            proposal = FixProposal(
                issue_id=f"agent-{change.record_ordinal}-{edit.start}",
                record_ordinal=record.ordinal,
                record_id=record.record_id,
                analyzer="agent",
                rule_id="agent_patch",
                level=AutofixLevel.REVIEW,
                confidence=1.0,
                fragment_start=edit.start,
                fragment_end=edit.end,
                before_fragment=edit.before,
                after_fragment=edit.after,
                before_text=translated,
                after_text=proposal_after,
            )
            valid, reason = validate_fix_proposal(proposal, record, qa.profile)
            if not valid:
                raise AgentPatchError(f"unsafe edit for {record.record_id}: {reason}")
        for edit in sorted(change.edits, key=lambda item: item.start, reverse=True):
            final_text = final_text[:edit.start] + edit.after + final_text[edit.end:]
        if final_text == translated:
            raise AgentPatchError(f"patch makes no change to {record.record_id}")
        for edit in change.edits:
            edits.append(
                TextEdit(
                    record_ordinal=record.ordinal,
                    record_id=record.record_id,
                    fragment_start=edit.start,
                    fragment_end=edit.end,
                    before_fragment=edit.before,
                    after_fragment=edit.after,
                    before_text=translated,
                    after_text=final_text,
                    rule_id="agent_patch",
                    level="review",
                )
            )
    return edits


def apply_agent_patch(qa: QAEngine, file_path: str | Path, patch_path: str | Path) -> dict[str, Any]:
    """Validate an agent patch on a temporary XML, apply it, then recheck or roll back."""
    target = Path(file_path).resolve()
    if not target.is_file():
        raise AgentPatchError(f"XML file not found: {target}")
    patch = _load_patch(patch_path)
    if _path_key(patch.file_path) != _path_key(target):
        raise AgentPatchError("patch targets a different XML path")

    document, records = _load_target_records(qa, target, patch)
    if document.raw_sha256.casefold() != patch.file_sha256.casefold():
        raise AgentPatchError("XML file changed since issue context was collected")
    edits = _prepare_edits(qa, patch, records)
    record_ids = {record.record_id for record in records.values()}
    project_context = ContextDiscovery().discover(target)
    before = qa.check_file(
        target,
        analyzers=_PATCH_CHECK_ANALYZERS,
        only_translated=False,
        record_ids=record_ids,
        progress=False,
        context=project_context,
    )
    if before.analyzer_errors:
        raise AgentPatchError("pre-patch check failed: " + "; ".join(before.analyzer_errors[:5]))

    with tempfile.TemporaryDirectory(prefix="modqa-agent-patch-") as temp_dir:
        candidate = Path(temp_dir) / target.name
        shutil.copy2(target, candidate)
        candidate_hash = sha256_bytes(candidate.read_bytes())
        EetWriter(
            EetParser(
                max_file_bytes=qa.config.max_file_bytes,
                max_field_chars=qa.config.max_field_chars,
            )
        ).apply(candidate, edits, expected_file_sha256=candidate_hash)
        candidate_result = qa.check_file(
            candidate,
            analyzers=_PATCH_CHECK_ANALYZERS,
            only_translated=False,
            record_ids=record_ids,
            progress=False,
            context=project_context,
        )
        new_blockers = _new_blockers(before, candidate_result, record_ids)
        if candidate_result.analyzer_errors or new_blockers:
            return {
                "schema_version": "1.0",
                "kind": "qa_agent_patch_result",
                "status": "rejected",
                "reason": "temporary recheck found analyzer failures or new blocking issues",
                "new_blocking_issues": new_blockers,
                "analyzer_errors": candidate_result.analyzer_errors[:10],
                "file_sha256": document.raw_sha256,
            }

    run_id = uuid4().hex
    backup_dir = qa.config.backup_dir or target.parent / ".qa_backups"
    journal_dir = qa.config.journal_dir or target.parent / ".qa_journal"
    written = EetWriter(
        EetParser(
            max_file_bytes=qa.config.max_file_bytes,
            max_field_chars=qa.config.max_field_chars,
        )
    ).apply(
        target,
        edits,
        expected_file_sha256=document.raw_sha256,
        backup_dir=backup_dir,
        journal_dir=journal_dir,
        run_id=run_id,
        metadata={"profile": qa.profile.meta.id, "source": "agent_patch"},
    )
    try:
        after = qa.check_file(
            target,
            analyzers=_PATCH_CHECK_ANALYZERS,
            only_translated=False,
            record_ids=record_ids,
            progress=False,
            context=project_context,
        )
    except Exception as exc:
        rollback_error = None
        try:
            rollback_run(run_id, journal_dir)
        except Exception as rollback_exc:  # noqa: BLE001 - include recovery state in the result
            rollback_error = f"{type(rollback_exc).__name__}: {rollback_exc}"
        return {
            "schema_version": "1.0",
            "kind": "qa_agent_patch_result",
            "status": "rolled_back" if rollback_error is None else "rollback_failed",
            "reason": f"post-apply recheck failed: {type(exc).__name__}: {exc}",
            "rollback_error": rollback_error,
            "file_path": str(target),
            "file_sha256": document.raw_sha256,
        }
    post_blockers = _new_blockers(before, after, record_ids)
    if after.analyzer_errors or post_blockers:
        rollback_error = None
        try:
            rollback_run(run_id, journal_dir)
        except Exception as exc:  # noqa: BLE001 - include recovery state in the result
            rollback_error = f"{type(exc).__name__}: {exc}"
        return {
            "schema_version": "1.0",
            "kind": "qa_agent_patch_result",
            "status": "rolled_back" if rollback_error is None else "rollback_failed",
            "reason": "post-apply recheck found analyzer failures or new blocking issues",
            "new_blocking_issues": post_blockers,
            "analyzer_errors": after.analyzer_errors[:10],
            "rollback_error": rollback_error,
            "file_path": str(target),
            "file_sha256": document.raw_sha256,
        }
    return {
        "schema_version": "1.0",
        "kind": "qa_agent_patch_result",
        "status": "applied",
        "file_path": str(target),
        "file_sha256": written.file_sha256_after,
        "applied_records": written.updated,
        "backup_path": str(written.backup_path) if written.backup_path else None,
        "journal_path": str(written.journal_path) if written.journal_path else None,
        "post_check_status": after.status.value,
        "post_check_issues": len(after.issues),
    }
