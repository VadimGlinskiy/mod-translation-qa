from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from mod_translation_qa.core.exceptions import EetWriteError, QaError
from mod_translation_qa.core.models import FixProposal
from mod_translation_qa.core.path_guard import find_translator_work_collision


def _merge_record_proposals(proposals: list[FixProposal]) -> str:
    before_text = proposals[0].before_text
    updated = before_text
    last_start = len(before_text)
    for proposal in sorted(proposals, key=lambda item: item.fragment_start, reverse=True):
        if proposal.before_text != before_text:
            raise EetWriteError(f"Conflicting source translations for record {proposal.record_id}")
        if proposal.fragment_end > last_start:
            raise EetWriteError(f"Overlapping patch edits for record {proposal.record_id}")
        if before_text[proposal.fragment_start : proposal.fragment_end] != proposal.before_fragment:
            raise EetWriteError(f"Patch fragment changed for record {proposal.record_id}")
        updated = (
            updated[: proposal.fragment_start]
            + proposal.after_fragment
            + updated[proposal.fragment_end :]
        )
        last_start = proposal.fragment_start
    return updated


def export_patch(proposals: list[FixProposal], output_path: str | Path) -> tuple[Path, int]:
    """Merge proposed full translations into an external idx -> text JSON patch file."""
    target = Path(output_path)
    work_reason = find_translator_work_collision(target)
    if work_reason:
        raise EetWriteError(f"Protected translator path: {work_reason}")
    by_record: dict[int, list[FixProposal]] = {}
    for proposal in proposals:
        by_record.setdefault(proposal.record_ordinal, []).append(proposal)
    updates = {str(ordinal): _merge_record_proposals(items) for ordinal, items in by_record.items()}

    merged: dict[str, str] = {}
    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EetWriteError(f"Cannot read existing QA patch {target}: {exc}") from exc
        if not isinstance(existing, dict) or any(
            not isinstance(key, str) or not key.isdecimal() or not isinstance(value, str)
            for key, value in existing.items()
        ):
            raise EetWriteError(f"Existing QA patch must be a JSON object of numeric indices to text: {target}")
        merged.update(existing)
    merged.update(updates)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary, target)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        if isinstance(exc, EetWriteError):
            raise
        raise EetWriteError(f"Could not atomically export QA patch {target}: {exc}") from exc
    return target, len(updates)


def export_versioned_patch(
    *,
    proposals: list[FixProposal],
    output_path: str | Path,
    project_id: str,
    qa_run_id: str,
    source_revision: str = "",
    translation_revision: str = "",
    reasons_by_issue: dict[str, str] | None = None,
) -> tuple[Path, dict[str, object]]:
    """Export a schema_version=2 correction package for Translation Core (QA-B03)."""
    from mod_translation_qa.core.models import sha256_text

    target = Path(output_path)
    work_reason = find_translator_work_collision(target)
    if work_reason:
        raise EetWriteError(f"Protected translator path: {work_reason}")

    by_record: dict[str, list[FixProposal]] = {}
    for proposal in proposals:
        by_record.setdefault(proposal.record_id, []).append(proposal)

    corrections: list[dict[str, object]] = []
    for record_id in sorted(by_record):
        items = by_record[record_id]
        before_text = items[0].before_text
        after_text = _merge_record_proposals(items)
        rules = sorted({f"{p.analyzer}.{p.rule_id}" for p in items})
        reason_parts = [
            reasons_by_issue.get(p.issue_id, p.rule_id)
            for p in items
            if reasons_by_issue
        ]
        corrections.append(
            {
                "record_id": record_id,
                "record_ordinal": items[0].record_ordinal,
                "expected_translation_sha256": sha256_text(before_text),
                "proposed_translation": after_text,
                "rule": rules[0] if len(rules) == 1 else ",".join(rules),
                "reason": "; ".join(dict.fromkeys(reason_parts)) if reason_parts else rules[0],
            }
        )

    payload: dict[str, object] = {
        "schema_version": "2",
        "project_id": project_id,
        "source_revision": source_revision,
        "translation_revision": translation_revision,
        "qa_run_id": qa_run_id,
        "corrections": corrections,
    }

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary, target)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        raise EetWriteError(f"Could not atomically export versioned QA patch {target}: {exc}") from exc
    return target, payload
