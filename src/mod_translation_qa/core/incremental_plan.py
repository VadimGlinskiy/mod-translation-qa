"""Incremental dependency-based recheck planning (QA-B04)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ChangeKind = Literal["typo", "name", "term", "dialogue", "quest", "profile_or_dict", "unknown"]


@dataclass(slots=True)
class RecheckPlan:
    mode: Literal["subset", "full_analyzer", "full_project"]
    record_ids: set[str] = field(default_factory=set)
    analyzers: set[str] = field(default_factory=set)
    reason: str = ""


def plan_incremental_recheck(
    change_kind: ChangeKind,
    *,
    changed_record_ids: set[str],
    dependent_record_ids: set[str] | None = None,
    affected_analyzers: set[str] | None = None,
) -> RecheckPlan:
    """Return the minimal safe recheck scope; falls back to full when equivalence isn't provable."""
    deps = dependent_record_ids or set()
    if change_kind == "profile_or_dict":
        return RecheckPlan(
            mode="full_analyzer" if affected_analyzers else "full_project",
            analyzers=set(affected_analyzers or ()),
            reason="profile or dictionary changed; rechecking full affected analyzer(s)",
        )
    if change_kind == "typo":
        return RecheckPlan(
            mode="subset",
            record_ids=set(changed_record_ids),
            analyzers=set(affected_analyzers or ()),
            reason="local typo fix affects only the modified record(s)",
        )
    if change_kind in {"name", "term", "dialogue", "quest"}:
        if not deps and change_kind in {"name", "term"}:
            return RecheckPlan(
                mode="full_project",
                reason=f"{change_kind} dependencies unavailable; falling back to full recheck",
            )
        return RecheckPlan(
            mode="subset",
            record_ids=set(changed_record_ids) | set(deps),
            analyzers=set(affected_analyzers or ()),
            reason=f"{change_kind} change rechecks modified record(s) and dependents",
        )
    return RecheckPlan(
        mode="full_project",
        reason="unknown change kind; falling back to full recheck",
    )
