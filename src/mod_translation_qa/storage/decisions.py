from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from mod_translation_qa.core.models import Issue, QaRunResult, sha256_text

DecisionVerdict = Literal["confirmed", "false_positive", "acceptable_variant", "needs_review"]
_VALID_VERDICTS = frozenset({"confirmed", "false_positive", "acceptable_variant", "needs_review"})


@dataclass(frozen=True, slots=True)
class EditorDecision:
    mod_scope: str
    record_uid: str
    rule_id: str
    rule_version: str
    translation_sha256: str
    verdict: DecisionVerdict
    reason: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "mod_scope": self.mod_scope,
            "record_uid": self.record_uid,
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "translation_sha256": self.translation_sha256,
            "verdict": self.verdict,
            "reason": self.reason,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EditorDecision:
        return cls(
            mod_scope=str(data["mod_scope"]),
            record_uid=str(data["record_uid"]),
            rule_id=str(data["rule_id"]),
            rule_version=str(data["rule_version"]),
            translation_sha256=str(data["translation_sha256"]),
            verdict=data["verdict"],
            reason=str(data.get("reason", "")),
            updated_at=str(data.get("updated_at", "")),
        )


class DecisionStore:
    """Persistent mod-scoped editor decisions that never leak across mods or stale text (X10)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _load_all(self) -> list[EditorDecision]:
        if not self.path.is_file():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return []
        return [EditorDecision.from_dict(item) for item in raw if isinstance(item, dict)]

    def _save_all(self, items: list[EditorDecision]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def record(
        self,
        *,
        mod_scope: str,
        record_uid: str,
        rule_id: str,
        rule_version: str,
        translation_text: str,
        verdict: DecisionVerdict,
        reason: str,
    ) -> EditorDecision:
        if verdict not in _VALID_VERDICTS:
            raise ValueError(f"Unsupported verdict: {verdict!r}")
        entry = EditorDecision(
            mod_scope=mod_scope,
            record_uid=record_uid,
            rule_id=rule_id,
            rule_version=rule_version,
            translation_sha256=sha256_text(translation_text),
            verdict=verdict,
            reason=reason,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        items = [
            d for d in self._load_all()
            if not (d.mod_scope == mod_scope and d.record_uid == record_uid and d.rule_id == rule_id)
        ]
        items.append(entry)
        self._save_all(items)
        return entry

    def lookup(
        self,
        *,
        mod_scope: str,
        record_uid: str,
        rule_id: str,
        rule_version: str,
        translation_text: str,
    ) -> EditorDecision | None:
        """Return matching decision ONLY if mod_scope, rule_version, and translation_sha256 all match."""
        t_sha = sha256_text(translation_text)
        for item in self._load_all():
            if (
                item.mod_scope == mod_scope
                and item.record_uid == record_uid
                and item.rule_id == rule_id
                and item.rule_version == rule_version
                and item.translation_sha256 == t_sha
            ):
                return item
        return None


def _issue_key(issue: Issue) -> tuple[str, str, str, str]:
    return (issue.record_uid, issue.analyzer, issue.rule_id, issue.original_fragment)


def compare_qa_runs(previous: QaRunResult, current: QaRunResult) -> dict[str, Any]:
    """Classify findings across two QA runs into new, remaining, resolved, and unverified (X10).

    A finding from `previous` missing in `current` is marked `unverified` (NOT `resolved`) when
    its analyzer was disabled/unavailable/errored or the current run had partial scope/filters.
    """
    prev_map = {_issue_key(i): i for i in previous.issues}
    curr_map = {_issue_key(i): i for i in current.issues}

    curr_analyzers = current.analyzer_status
    curr_truncated = bool(current.coverage.get("limitations")) and any(
        lim.startswith(("truncated_by_limit", "filtered_by_status", "filtered_by_record_id", "interrupted"))
        for lim in current.coverage.get("limitations", [])
    )

    new_issues: list[dict[str, Any]] = []
    remaining_issues: list[dict[str, Any]] = []
    resolved_issues: list[dict[str, Any]] = []
    unverified_issues: list[dict[str, Any]] = []

    for key, issue in curr_map.items():
        item = {"record_uid": issue.record_uid, "analyzer": issue.analyzer, "rule_id": issue.rule_id, "fragment": issue.original_fragment}
        if key in prev_map:
            remaining_issues.append(item)
        else:
            new_issues.append(item)

    for key, issue in prev_map.items():
        if key in curr_map:
            continue
        item = {"record_uid": issue.record_uid, "analyzer": issue.analyzer, "rule_id": issue.rule_id, "fragment": issue.original_fragment}
        an_status = curr_analyzers.get(issue.analyzer)
        if an_status not in ("ok", "fallback_no_hunspell") or curr_truncated:
            item["reason"] = "analyzer_not_run_or_unavailable" if an_status not in ("ok", "fallback_no_hunspell") else "current_run_filtered_or_partial"
            unverified_issues.append(item)
        else:
            resolved_issues.append(item)

    return {
        "previous_run_id": previous.run_id,
        "current_run_id": current.run_id,
        "new": new_issues,
        "remaining": remaining_issues,
        "resolved": resolved_issues,
        "unverified": unverified_issues,
    }
