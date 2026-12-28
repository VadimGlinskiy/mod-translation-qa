"""Batch review and root-cause grouping for QA findings (QA-B01, QA-B02)."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Literal

from mod_translation_qa.core.models import Issue
from mod_translation_qa.storage.decisions import DecisionScope, DecisionStore, DecisionVerdict

BatchAction = Literal[
    "confirm",
    "correct",
    "false_positive",
    "allow_variant",
    "defer",
    "needs_context",
]

_ACTION_TO_VERDICT: dict[str, DecisionVerdict] = {
    "confirm": "confirmed",
    "correct": "confirmed",
    "false_positive": "false_positive",
    "allow_variant": "acceptable_variant",
    "defer": "needs_review",
    "needs_context": "needs_review",
}


def _group_key(issue: Issue) -> tuple[str, str, str]:
    frag = " ".join((issue.original_fragment or "").split()).casefold()
    # Simple shared-prefix root so inflected Russian forms (Драд/Драда/Драду) cluster together
    if len(frag) >= 5 and " " not in frag:
        frag_root = frag[:4]
    else:
        frag_root = frag[:48]
    return (issue.analyzer, issue.rule_id, frag_root)


@dataclass(slots=True)
class IssueGroup:
    group_id: str
    analyzer: str
    rule_id: str
    root_label: str
    count: int
    issue_ids: list[str] = field(default_factory=list)
    examples: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "analyzer": self.analyzer,
            "rule_id": self.rule_id,
            "root_label": self.root_label,
            "count": self.count,
            "issue_ids": self.issue_ids,
            "examples": self.examples,
        }


def group_issues_by_root_cause(issues: list[Issue], *, max_examples: int = 3) -> list[IssueGroup]:
    """Cluster homogeneous findings (same analyzer/rule/stem) into review groups (QA-B02)."""
    buckets: dict[tuple[str, str, str], list[Issue]] = defaultdict(list)
    for issue in issues:
        buckets[_group_key(issue)].append(issue)

    groups: list[IssueGroup] = []
    for (analyzer, rule_id, root_label), items in sorted(
        buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])
    ):
        digest = hashlib.sha256(f"{analyzer}|{rule_id}|{root_label}".encode("utf-8")).hexdigest()[:10]
        examples = [
            {
                "issue_id": it.issue_id,
                "record_id": it.record_id,
                "fragment": it.original_fragment[:80],
                "message": it.message[:120],
            }
            for it in items[:max_examples]
        ]
        groups.append(
            IssueGroup(
                group_id=f"grp_{digest}",
                analyzer=analyzer,
                rule_id=rule_id,
                root_label=root_label,
                count=len(items),
                issue_ids=[it.issue_id for it in items],
                examples=examples,
            )
        )
    return groups


def build_review_batch(
    issues: list[Issue],
    *,
    run_id: str,
    limit_groups: int = 10,
) -> dict[str, Any]:
    """Build a compact batch review payload for `modqa review-next` (QA-B01)."""
    groups = group_issues_by_root_cause(issues)
    selected = groups[: max(1, limit_groups)]
    fp_raw = "|".join(f"{run_id}:{g.group_id}:{g.count}" for g in selected)
    batch_id = f"qarb_{hashlib.sha256(fp_raw.encode('utf-8')).hexdigest()[:10]}"
    return {
        "batch_id": batch_id,
        "run_id": run_id,
        "total_groups": len(groups),
        "groups": [g.to_dict() for g in selected],
        "allowed_actions": sorted(_ACTION_TO_VERDICT.keys()),
    }


def apply_review_batch_decisions(
    *,
    batch: dict[str, Any],
    issues_by_id: dict[str, Issue],
    decisions_payload: list[dict[str, Any]],
    store: DecisionStore,
    mod_scope: str,
    profile_version: str = "",
    rule_version: str = "1.0",
) -> dict[str, Any]:
    """Validate and persist batch review decisions into DecisionStore (QA-B01)."""
    expected_groups = {g["group_id"]: g for g in batch.get("groups", []) if isinstance(g, dict)}
    applied = 0
    skipped = 0
    errors: list[str] = []

    for entry in decisions_payload:
        group_id = str(entry.get("group_id") or "")
        action = str(entry.get("action") or "")
        reason = str(entry.get("reason") or "")
        scope_raw = str(entry.get("scope") or "record")
        scope: DecisionScope = (
            scope_raw if scope_raw in {"fragment", "record", "entity", "project", "game", "global"} else "record"  # type: ignore[assignment]
        )
        if group_id not in expected_groups:
            errors.append(f"Unknown or stale group_id: {group_id}")
            skipped += 1
            continue
        verdict = _ACTION_TO_VERDICT.get(action)
        if verdict is None:
            errors.append(f"Unsupported action {action!r} for {group_id}")
            skipped += 1
            continue
        group = expected_groups[group_id]
        for issue_id in group.get("issue_ids", []):
            issue = issues_by_id.get(issue_id)
            if issue is None:
                skipped += 1
                continue
            store.record(
                mod_scope=mod_scope,
                record_uid=issue.record_uid or issue.record_id,
                rule_id=issue.rule_id,
                rule_version=rule_version,
                translation_text=issue.translated_text,
                original_text=issue.original_text,
                profile_version=profile_version,
                scope=scope,
                scope_key=issue.original_fragment if scope == "fragment" else "",
                verdict=verdict,
                reason=reason or f"batch:{batch.get('batch_id', '')}:{action}",
            )
            applied += 1

    return {
        "batch_id": batch.get("batch_id", ""),
        "applied": applied,
        "skipped": skipped,
        "errors": errors,
        "ok": len(errors) == 0,
    }
