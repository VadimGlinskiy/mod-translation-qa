"""Issue serialization and run comparison handlers (AUD-17)."""
from __future__ import annotations

from typing import Any

from mod_translation_qa.services import ServiceError


def serialize_issue(issue: Any, index: int) -> dict[str, Any]:
    ctx = getattr(issue, "context", None) or {}
    bdd_canon = ""
    if isinstance(ctx, dict):
        for key in ("bdd_translation", "canon_translation", "canonical", "expected_translation"):
            val = ctx.get(key)
            if isinstance(val, str) and val.strip():
                bdd_canon = val.strip()
                break
        if not bdd_canon and str(getattr(issue, "source", "") or "") == "bdd":
            sug = getattr(issue, "suggestion", None)
            if isinstance(sug, str) and sug.strip():
                bdd_canon = sug.strip()
    return {
        "index": index,
        "issue_id": str(getattr(issue, "issue_id", "") or ""),
        "analyzer": str(getattr(issue, "analyzer", "") or ""),
        "record_id": issue.record_id,
        "rule_id": issue.rule_id,
        "severity": issue.severity.value,
        "category": issue.category.value,
        "message": issue.message,
        "original_text": getattr(issue, "original_text", "") or "",
        "translated_text": getattr(issue, "translated_text", "") or "",
        "original_fragment": issue.original_fragment,
        "suggestion": issue.suggestion,
        "bdd_canon": bdd_canon,
    }


def runs_list(snapshots: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "runs": [
            {
                "run_id": s["run_id"],
                "profile_id": s["profile_id"],
                "total": s["total"],
                "analyzers": s["analyzers"],
            }
            for s in snapshots.values()
        ]
    }


def runs_compare(snapshots: dict[str, dict[str, Any]], params: dict[str, Any]) -> dict[str, Any]:
    old_id = str(params.get("old_run_id") or "")
    new_id = str(params.get("new_run_id") or "")
    old_snap = snapshots.get(old_id)
    new_snap = snapshots.get(new_id)
    if old_snap is None or new_snap is None:
        raise ServiceError("not_found", "one or both run_id snapshots not found")
    old_set = set(old_snap["keys"])
    new_set = set(new_snap["keys"])
    added = sorted(new_set - old_set)
    resolved = sorted(old_set - new_set)
    remaining = sorted(old_set & new_set)
    return {
        "old_run_id": old_id,
        "new_run_id": new_id,
        "old_profile": old_snap["profile_id"],
        "new_profile": new_snap["profile_id"],
        "old_analyzers": old_snap["analyzers"],
        "new_analyzers": new_snap["analyzers"],
        "new_count": len(added),
        "resolved_count": len(resolved),
        "remaining_count": len(remaining),
        "new_samples": added[:10],
        "resolved_samples": resolved[:10],
    }
