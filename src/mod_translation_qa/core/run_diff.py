"""Compare two QA runs and track record/issue lifecycle across mod updates (QA10, QA11)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from mod_translation_qa.core.models import EetRecord, Issue


def _record_key(rec: EetRecord) -> str:
    return rec.record_uid


def _record_context_sig(rec: EetRecord) -> str:
    return f"{rec.comment.strip()}|{rec.perso.strip()}"


@dataclass
class RunRecordDiff:
    unchanged: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)


@dataclass
class RunIssueDiff:
    new: list[tuple[str, str, str]] = field(default_factory=list)
    persisting: list[tuple[str, str, str]] = field(default_factory=list)
    resolved: list[tuple[str, str, str]] = field(default_factory=list)
    reintroduced: list[tuple[str, str, str]] = field(default_factory=list)
    unrechecked: list[tuple[str, str, str]] = field(default_factory=list)


@dataclass
class RunComparison:
    records: RunRecordDiff
    issues: RunIssueDiff
    recheck_scope: set[str] = field(default_factory=set)
    force_full_analyzers: list[str] = field(default_factory=list)
    reason: str = ""


def _issue_key(issue: Issue) -> tuple[str, str, str]:
    rec_key = issue.record_uid or issue.record_id
    return (rec_key, issue.analyzer, issue.rule_id)


def compare_qa_runs(
    *,
    old_records: list[EetRecord],
    new_records: list[EetRecord],
    old_issues: list[Issue],
    new_issues: list[Issue],
    old_analyzer_status: dict[str, str] | None = None,
    new_analyzer_status: dict[str, str] | None = None,
    previously_resolved_keys: set[tuple[str, str, str]] | None = None,
    profile_changed: bool = False,
    disabled_rules: set[str] | None = None,
) -> RunComparison:
    """
    Compare two QA runs (QA10):
    - Matches records by composite identity (`record_uid`), original text, and context.
    - Never marks an issue `resolved` if its record was removed, its rule was disabled,
      or its analyzer was unavailable/skipped in the new run (`unrechecked`).
    - Computes `recheck_scope` (changed + new records) for incremental verification (QA11).
    """
    old_by_id: dict[str, list[EetRecord]] = defaultdict(list)
    new_by_id: dict[str, list[EetRecord]] = defaultdict(list)
    for r in old_records:
        old_by_id[_record_key(r)].append(r)
    for r in new_records:
        new_by_id[_record_key(r)].append(r)

    rec_diff = RunRecordDiff()
    recheck_scope: set[str] = set()
    has_ambiguity = False

    for key, n_list in new_by_id.items():
        o_list = old_by_id.get(key, [])
        if not o_list:
            if len(n_list) > 1:
                rec_diff.ambiguous.append(key)
                recheck_scope.add(key)
                has_ambiguity = True
            else:
                rec_diff.new.append(key)
                recheck_scope.add(key)
            continue
        if len(o_list) > 1 or len(n_list) > 1:
            rec_diff.ambiguous.append(key)
            recheck_scope.add(key)
            has_ambiguity = True
            continue
        o_rec, n_rec = o_list[0], n_list[0]
        if (
            o_rec.original != n_rec.original
            or o_rec.translation != n_rec.translation
            or _record_context_sig(o_rec) != _record_context_sig(n_rec)
        ):
            rec_diff.changed.append(key)
            recheck_scope.add(key)
        else:
            rec_diff.unchanged.append(key)

    for key in old_by_id:
        if key not in new_by_id:
            rec_diff.removed.append(key)

    # Normalize record keys in issue comparison
    old_rec_keys = set(old_by_id.keys())
    new_rec_keys = set(new_by_id.keys())
    new_status = new_analyzer_status or {}
    disabled = disabled_rules or set()
    prev_resolved = previously_resolved_keys or set()

    old_issue_keys = {_issue_key(i) for i in old_issues}
    new_issue_keys = {_issue_key(i) for i in new_issues}
    issue_diff = RunIssueDiff()

    for ik in sorted(new_issue_keys):
        if ik in old_issue_keys:
            issue_diff.persisting.append(ik)
        elif ik in prev_resolved:
            issue_diff.reintroduced.append(ik)
        else:
            issue_diff.new.append(ik)

    for ik in sorted(old_issue_keys - new_issue_keys):
        rec_k, analyzer, rule_id = ik
        a_status = new_status.get(analyzer, "ok")
        # Never close an issue due to deleted record, disabled rule, or unavailable analyzer
        if rec_k not in new_rec_keys or rule_id in disabled or a_status != "ok" or profile_changed:
            issue_diff.unrechecked.append(ik)
        else:
            issue_diff.resolved.append(ik)

    force_full: list[str] = []
    reason = ""
    if profile_changed:
        force_full = sorted(new_status.keys()) if new_status else ["all"]
        reason = "profile_changed"
    elif has_ambiguity:
        force_full = sorted({a for (_, a, _) in old_issue_keys | new_issue_keys}) or ["all"]
        reason = "ambiguous_record_identities"

    return RunComparison(
        records=rec_diff,
        issues=issue_diff,
        recheck_scope=recheck_scope,
        force_full_analyzers=force_full,
        reason=reason,
    )


def summarize_run_comparison(comp: RunComparison) -> dict[str, Any]:
    return {
        "records": {
            "unchanged": len(comp.records.unchanged),
            "changed": len(comp.records.changed),
            "new": len(comp.records.new),
            "removed": len(comp.records.removed),
            "ambiguous": len(comp.records.ambiguous),
        },
        "issues": {
            "new": len(comp.issues.new),
            "persisting": len(comp.issues.persisting),
            "resolved": len(comp.issues.resolved),
            "reintroduced": len(comp.issues.reintroduced),
            "unrechecked": len(comp.issues.unrechecked),
        },
        "recheck_scope_count": len(comp.recheck_scope),
        "force_full_analyzers": comp.force_full_analyzers,
        "reason": comp.reason,
    }
