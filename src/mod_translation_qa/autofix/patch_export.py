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
