from __future__ import annotations

import re
from collections import deque

from mod_translation_qa.core.models import EetRecord

_NPC_RE = re.compile(r"(?:NPC|Speaker|Персонаж)\s*:\s*([^|\r\n]+)", re.IGNORECASE)
_QUEST_RE = re.compile(r"(?:Quest|Квест)\s*:\s*([^|\r\n]+)", re.IGNORECASE)


def speaker_of(record: EetRecord) -> str | None:
    match = _NPC_RE.search(record.comment or "")
    return match.group(1).strip() if match else None


def quest_of(record: EetRecord) -> str | None:
    match = _QUEST_RE.search(record.comment or "")
    return match.group(1).strip() if match else None


def _summary(record: EetRecord) -> dict:
    return {
        "record_id": record.record_id,
        "ordinal": record.ordinal,
        "original": record.original[:300],
        "translation": record.translation[:300],
        "speaker": speaker_of(record),
        "quest": quest_of(record),
    }


class RecordNeighbors:
    """Bounded neighbor index: file order plus DIAL/quest grouping."""

    def __init__(self, window: int = 3) -> None:
        self.window = window
        self._recent: deque[EetRecord] = deque(maxlen=window + 1)
        self._group_last: dict[str, EetRecord] = {}
        self._group_pending: dict[int, dict[str, str | bool]] = {}

    def observe(self, record: EetRecord) -> None:
        group = record.identity.edid or quest_of(record) or ""
        if group:
            prev = self._group_last.get(group)
            if prev is not None:
                self._group_pending.setdefault(
                    record.ordinal,
                    {
                        "previous": _summary(prev),
                        "same_group": True,
                        "context_order_reliable": False,
                    },
                )
            self._group_last[group] = record
        if self._recent:
            immediate = self._recent[-1]
            entry = self._group_pending.setdefault(record.ordinal, {})
            entry.setdefault("previous", _summary(immediate))
            entry.setdefault("same_group", False)
            entry.setdefault("context_order_reliable", True)
        self._recent.append(record)

    def enrich_issue_context(self, record: EetRecord, issue_context: dict) -> dict:
        result = dict(issue_context)
        result.setdefault("speaker", speaker_of(record))
        result.setdefault("quest", quest_of(record))
        result.setdefault("GRUP", record.identity.grup)
        result.setdefault("EDID", record.identity.edid)
        result.setdefault("CHAMP", record.identity.champ)
        result.setdefault("INDEX", record.identity.index)
        info = self._group_pending.pop(record.ordinal, {})
        if info:
            result.setdefault("previous", info.get("previous"))
            result.setdefault("same_group", info.get("same_group", False))
            result.setdefault("context_order_reliable", info.get("context_order_reliable", False))
        return result

    def next_of(self, record: EetRecord) -> dict | None:
        for recent in self._recent:
            if recent.ordinal > record.ordinal:
                return _summary(recent)
        return None
