"""Compare two QA runs and track record/issue lifecycle across mod updates (QA10, QA11, QA15, QA16)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mod_translation_qa.core.models import EetRecord, Issue, QaRunResult


def _record_key(rec: EetRecord) -> str:
    return rec.record_uid


def _record_context_sig(rec: EetRecord) -> str:
    return f"{rec.comment.strip()}|{rec.perso.strip()}"


def _norm_ws(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def _context_sides(issue: Issue, window: int = 24) -> tuple[str, str]:
    """Return normalized (left, right) text surrounding the issue fragment (offset-independent)."""
    src = issue.translated_text or issue.original_text or ""
    if not src:
        return "", ""
    start = issue.fragment_start
    end = issue.fragment_end
    if start is None or end is None or start < 0 or end > len(src) or start > end:
        frag = issue.original_fragment or ""
        idx = src.find(frag) if frag else -1
        if idx < 0:
            return "", ""
        start, end = idx, idx + len(frag)
    left = _norm_ws(src[max(0, start - window) : start])
    right = _norm_ws(src[end : min(len(src), end + window)])
    return left, right


def _surrounding_context(issue: Issue, window: int = 24) -> str:
    left, right = _context_sides(issue, window=window)
    return f"{left}|{right}"


def _context_similarity(old_issue: Issue, new_issue: Issue, window: int = 24) -> int:
    """Shared suffix length on left + shared prefix length on right."""
    ol, or_ = _context_sides(old_issue, window=window)
    nl, nr = _context_sides(new_issue, window=window)
    l_score = 0
    for a, b in zip(reversed(ol), reversed(nl)):
        if a != b:
            break
        l_score += 1
    r_score = 0
    for a, b in zip(or_, nr):
        if a != b:
            break
        r_score += 1
    return l_score + r_score


def issue_occurrence_signature(issue: Issue) -> tuple[str, str, str, str, str]:
    """Composite key distinguishing same IDs across files and repeated rules inside one record (QA16)."""
    file_label = Path(issue.file_path).name.casefold() if issue.file_path else ""
    rec_key = issue.record_uid or issue.record_id
    return (file_label, rec_key, issue.analyzer, issue.rule_id, _norm_ws(issue.original_fragment))


def match_issue_occurrences(
    old_issues: list[Issue],
    new_issues: list[Issue],
) -> tuple[list[tuple[Issue, Issue]], list[Issue], list[Issue]]:
    """
    One-to-one occurrence matcher across two runs (QA16):
    1. Exact match on (file, record_uid, analyzer, rule_id, fragment, surrounding_context).
    2. Best surrounding-context similarity (shared left suffix + shared right prefix) within same base signature.
    3. Fallback one-to-one match on (file, record_uid, analyzer, rule_id, fragment).
    Returns (matched_pairs, unmatched_old, unmatched_new).
    """
    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[Issue, Issue]] = []

    old_by_full: dict[tuple[str, str, str, str, str, str], list[int]] = defaultdict(list)
    for idx, oi in enumerate(old_issues):
        old_by_full[(*issue_occurrence_signature(oi), _surrounding_context(oi))].append(idx)

    # Pass 1: exact surrounding context match
    for n_idx, ni in enumerate(new_issues):
        full_key = (*issue_occurrence_signature(ni), _surrounding_context(ni))
        candidates = old_by_full.get(full_key)
        if candidates:
            o_idx = candidates.pop(0)
            matched_old.add(o_idx)
            matched_new.add(n_idx)
            pairs.append((old_issues[o_idx], ni))

    # Pass 2: best context similarity within same base signature (handles paragraph inserted before a defect)
    old_by_base: dict[tuple[str, str, str, str, str], list[int]] = defaultdict(list)
    for o_idx, oi in enumerate(old_issues):
        if o_idx not in matched_old:
            old_by_base[issue_occurrence_signature(oi)].append(o_idx)

    scored_candidates: list[tuple[int, int, int]] = []
    for n_idx, ni in enumerate(new_issues):
        if n_idx in matched_new:
            continue
        base_key = issue_occurrence_signature(ni)
        for o_idx in old_by_base.get(base_key, ()):
            score = _context_similarity(old_issues[o_idx], ni)
            if score > 0:
                scored_candidates.append((score, o_idx, n_idx))
    scored_candidates.sort(key=lambda t: (-t[0], t[1], t[2]))
    for _score, o_idx, n_idx in scored_candidates:
        if o_idx not in matched_old and n_idx not in matched_new:
            matched_old.add(o_idx)
            matched_new.add(n_idx)
            pairs.append((old_issues[o_idx], new_issues[n_idx]))

    # Pass 3: fallback one-to-one match by base signature
    for n_idx, ni in enumerate(new_issues):
        if n_idx in matched_new:
            continue
        base_key = issue_occurrence_signature(ni)
        for o_idx in old_by_base.get(base_key, ()):
            if o_idx not in matched_old:
                matched_old.add(o_idx)
                matched_new.add(n_idx)
                pairs.append((old_issues[o_idx], ni))
                break

    unmatched_old = [oi for idx, oi in enumerate(old_issues) if idx not in matched_old]
    unmatched_new = [ni for idx, ni in enumerate(new_issues) if idx not in matched_new]
    return pairs, unmatched_old, unmatched_new


def _issue_item(issue: Issue) -> dict[str, Any]:
    return {
        "file": Path(issue.file_path).name if issue.file_path else "",
        "record_uid": issue.record_uid or issue.record_id,
        "analyzer": issue.analyzer,
        "rule_id": issue.rule_id,
        "severity": issue.severity.value,
        "fragment": issue.original_fragment,
        "fragment_start": issue.fragment_start,
        "fragment_end": issue.fragment_end,
    }


def compare_run_results(previous: QaRunResult, current: QaRunResult) -> dict[str, Any]:
    """Unified run comparison used by BOTH storage/decisions.py and CLI agent compare (QA15-QA17)."""
    pairs, unmatched_old, unmatched_new = match_issue_occurrences(previous.issues, current.issues)

    curr_analyzers = current.analyzer_status
    curr_truncated = bool(current.coverage.get("limitations")) and any(
        lim.startswith(("truncated_by_limit", "filtered_by_status", "filtered_by_record_id", "interrupted"))
        for lim in current.coverage.get("limitations", [])
    )

    new_items = [_issue_item(ni) for ni in unmatched_new]
    remaining_items = [_issue_item(ni) for _oi, ni in pairs]
    resolved_items: list[dict[str, Any]] = []
    unverified_items: list[dict[str, Any]] = []

    for oi in unmatched_old:
        item = _issue_item(oi)
        an_status = curr_analyzers.get(oi.analyzer)
        if an_status not in ("ok", "fallback_no_hunspell") or curr_truncated:
            item["reason"] = (
                "analyzer_not_run_or_unavailable"
                if an_status not in ("ok", "fallback_no_hunspell")
                else "current_run_filtered_or_partial"
            )
            unverified_items.append(item)
        else:
            resolved_items.append(item)

    return {
        "previous_run_id": previous.run_id,
        "current_run_id": current.run_id,
        "previous_coverage": previous.coverage,
        "current_coverage": current.coverage,
        "counts": {
            "new": len(new_items),
            "remaining": len(remaining_items),
            "resolved": len(resolved_items),
            "unverified": len(unverified_items),
        },
        "new": new_items,
        "remaining": remaining_items,
        "resolved": resolved_items,
        "unverified": unverified_items,
    }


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


def compare_record_lifecycle(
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
    """Compare two QA runs by record identity + one-to-one issue occurrence matching."""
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

    new_rec_keys = set(new_by_id.keys())
    new_status = new_analyzer_status or {}
    disabled = disabled_rules or set()
    prev_resolved = previously_resolved_keys or set()

    pairs, unmatched_old, unmatched_new = match_issue_occurrences(old_issues, new_issues)
    issue_diff = RunIssueDiff()

    for _oi, ni in pairs:
        issue_diff.persisting.append(_issue_key(ni))
    for ni in unmatched_new:
        ik = _issue_key(ni)
        if ik in prev_resolved:
            issue_diff.reintroduced.append(ik)
        else:
            issue_diff.new.append(ik)
    for oi in unmatched_old:
        ik = _issue_key(oi)
        rec_k, analyzer, rule_id = ik
        a_status = new_status.get(analyzer, "ok")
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
        force_full = sorted({i.analyzer for i in old_issues + new_issues}) or ["all"]
        reason = "ambiguous_record_identities"

    return RunComparison(
        records=rec_diff,
        issues=issue_diff,
        recheck_scope=recheck_scope,
        force_full_analyzers=force_full,
        reason=reason,
    )


# Backward-compatible alias (QA-D04); canonical snapshot comparison is compare_run_results().
compare_qa_runs = compare_record_lifecycle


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
