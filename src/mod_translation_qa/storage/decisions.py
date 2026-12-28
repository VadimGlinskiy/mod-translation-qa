from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from mod_translation_qa.core.models import Issue, QaRunResult, sha256_text

DecisionVerdict = Literal["confirmed", "false_positive", "acceptable_variant", "needs_review"]
DecisionScope = Literal["fragment", "record", "entity", "project", "game", "global"]
_VALID_VERDICTS = frozenset({"confirmed", "false_positive", "acceptable_variant", "needs_review"})
_SCOPE_PRIORITY: dict[str, int] = {
    "fragment": 0,
    "record": 1,
    "entity": 2,
    "project": 3,
    "game": 4,
    "global": 5,
}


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
    scope: DecisionScope = "record"
    scope_key: str = ""
    original_sha256: str = ""
    context_sha256: str = ""
    profile_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "mod_scope": self.mod_scope,
            "record_uid": self.record_uid,
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "translation_sha256": self.translation_sha256,
            "verdict": self.verdict,
            "reason": self.reason,
            "updated_at": self.updated_at,
        }
        if self.scope != "record":
            data["scope"] = self.scope
        if self.scope_key:
            data["scope_key"] = self.scope_key
        if self.original_sha256:
            data["original_sha256"] = self.original_sha256
        if self.context_sha256:
            data["context_sha256"] = self.context_sha256
        if self.profile_version:
            data["profile_version"] = self.profile_version
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EditorDecision:
        raw_scope = str(data.get("scope") or "record")
        scope: DecisionScope = raw_scope if raw_scope in _SCOPE_PRIORITY else "record"  # type: ignore[assignment]
        return cls(
            mod_scope=str(data["mod_scope"]),
            record_uid=str(data["record_uid"]),
            rule_id=str(data["rule_id"]),
            rule_version=str(data["rule_version"]),
            translation_sha256=str(data["translation_sha256"]),
            verdict=data["verdict"],
            reason=str(data.get("reason", "")),
            updated_at=str(data.get("updated_at", "")),
            scope=scope,
            scope_key=str(data.get("scope_key", "")),
            original_sha256=str(data.get("original_sha256", "")),
            context_sha256=str(data.get("context_sha256", "")),
            profile_version=str(data.get("profile_version", "")),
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
        scope: DecisionScope = "record",
        scope_key: str = "",
        original_text: str = "",
        context_sig: str = "",
        profile_version: str = "",
    ) -> EditorDecision:
        if verdict not in _VALID_VERDICTS:
            raise ValueError(f"Unsupported verdict: {verdict!r}")
        if scope not in _SCOPE_PRIORITY:
            raise ValueError(f"Unsupported decision scope: {scope!r}")
        entry = EditorDecision(
            mod_scope=mod_scope,
            record_uid=record_uid,
            rule_id=rule_id,
            rule_version=rule_version,
            translation_sha256=sha256_text(translation_text),
            verdict=verdict,
            reason=reason,
            updated_at=datetime.now(timezone.utc).isoformat(),
            scope=scope,
            scope_key=scope_key,
            original_sha256=sha256_text(original_text) if original_text else "",
            context_sha256=sha256_text(context_sig) if context_sig else "",
            profile_version=profile_version,
        )
        items = [
            d for d in self._load_all()
            if not (
                d.mod_scope == mod_scope
                and d.record_uid == record_uid
                and d.rule_id == rule_id
                and d.scope == scope
                and d.scope_key == scope_key
            )
        ]
        items.append(entry)
        self._save_all(items)
        return entry

    def lookup_scoped(
        self,
        *,
        mod_scope: str,
        record_uid: str,
        rule_id: str,
        rule_version: str,
        translation_text: str,
        original_text: str = "",
        context_sig: str = "",
        profile_version: str = "",
        fragment: str = "",
        entity_key: str = "",
        game: str = "",
    ) -> EditorDecision | None:
        """Return the narrowest valid decision matching scope & invalidation hashes (QA-A03)."""
        t_sha = sha256_text(translation_text)
        o_sha = sha256_text(original_text) if original_text else ""
        c_sha = sha256_text(context_sig) if context_sig else ""
        candidates: list[tuple[int, EditorDecision]] = []
        for item in self._load_all():
            if item.rule_id != rule_id or item.rule_version != rule_version:
                continue
            if item.profile_version and profile_version and item.profile_version != profile_version:
                continue
            if item.original_sha256 and o_sha and item.original_sha256 != o_sha:
                continue
            if item.context_sha256 and c_sha and item.context_sha256 != c_sha:
                continue
            if item.scope == "fragment":
                if (
                    item.mod_scope == mod_scope
                    and item.record_uid == record_uid
                    and item.translation_sha256 == t_sha
                    and (not item.scope_key or item.scope_key == fragment)
                ):
                    candidates.append((_SCOPE_PRIORITY["fragment"], item))
            elif item.scope == "record":
                if (
                    item.mod_scope == mod_scope
                    and item.record_uid == record_uid
                    and item.translation_sha256 == t_sha
                ):
                    candidates.append((_SCOPE_PRIORITY["record"], item))
            elif item.scope == "entity":
                if entity_key and item.mod_scope == mod_scope and item.scope_key == entity_key:
                    candidates.append((_SCOPE_PRIORITY["entity"], item))
            elif item.scope == "project":
                if item.mod_scope == mod_scope:
                    candidates.append((_SCOPE_PRIORITY["project"], item))
            elif item.scope == "game":
                if game and item.scope_key == game:
                    candidates.append((_SCOPE_PRIORITY["game"], item))
            elif item.scope == "global":
                candidates.append((_SCOPE_PRIORITY["global"], item))
        if not candidates:
            return None
        candidates.sort(key=lambda pair: pair[0])
        return candidates[0][1]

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


def compare_qa_runs(previous: QaRunResult, current: QaRunResult) -> dict[str, Any]:
    """Classify findings across two QA runs using the unified core/run_diff matcher (QA15-QA16)."""
    from mod_translation_qa.core.run_diff import compare_run_results

    return compare_run_results(previous, current)
