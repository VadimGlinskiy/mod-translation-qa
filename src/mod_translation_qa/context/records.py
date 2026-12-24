from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
import re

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
        "form_id": record.identity.form_id,
        "edid": record.identity.edid,
        "champ": record.identity.champ,
        "index": record.identity.index,
        "ordinal": record.ordinal,
        "original": record.original[:300],
        "translation": record.translation[:300],
        "speaker": speaker_of(record),
        "quest": quest_of(record),
    }


@dataclass(frozen=True, slots=True)
class _RecordRef:
    record_id: str
    ordinal: int
    index: int | None
    keys: tuple[tuple[str, ...], ...]
    summary: dict


@dataclass(frozen=True, slots=True)
class _GroupIndex:
    by_ordinal: tuple[tuple[int, str], ...]
    index_values: tuple[int, ...]
    by_index: tuple[tuple[int, int, str], ...]


class RecordNeighbors:
    """Index adjacent records by EET metadata, then use file order as fallback."""

    def __init__(self) -> None:
        self._group_records: dict[tuple[str, ...], list[_RecordRef]] = {}
        self._record_refs: dict[str, _RecordRef] = {}
        self._records: list[_RecordRef] = []
        self._group_indexes: dict[tuple[str, ...], _GroupIndex] = {}
        self._neighbor_info: dict[str, dict[str, str | bool | dict | None]] = {}

    def observe(self, record: EetRecord) -> None:
        keys = self._group_keys(record)
        ref = _RecordRef(
            record.record_id,
            record.ordinal,
            _numeric_index(record.identity.index),
            tuple(keys),
            _summary(record),
        )
        self._record_refs[record.record_id] = ref
        self._records.append(ref)
        for key in keys:
            self._group_records.setdefault(key, []).append(ref)

    def index(self, records: Iterable[EetRecord]) -> None:
        for record in records:
            self.observe(record)
        self.finalize()

    def finalize(self) -> None:
        ordered = sorted(self._records, key=lambda ref: ref.ordinal)
        by_ordinal = {ref.ordinal: index for index, ref in enumerate(ordered)}
        self._group_indexes = {
            key: _GroupIndex(
                by_ordinal=tuple(sorted((ref.ordinal, ref.record_id) for ref in refs)),
                index_values=tuple(sorted(ref.index for ref in refs if ref.index is not None)),
                by_index=tuple(
                    sorted(
                        (ref.index, ref.ordinal, ref.record_id)
                        for ref in refs
                        if ref.index is not None
                    )
                ),
            )
            for key, refs in self._group_records.items()
        }
        for ref in ordered:
            previous, previous_reliable, previous_group = self._metadata_neighbor(ref, before=True)
            following, next_reliable, next_group = self._metadata_neighbor(ref, before=False)
            position = by_ordinal[ref.ordinal]
            if previous is None and position > 0:
                previous = ordered[position - 1]
                previous_reliable = False
                previous_group = False
            if following is None and position + 1 < len(ordered):
                following = ordered[position + 1]
                next_reliable = False
                next_group = False
            if previous is not None and following is not None and previous.record_id == following.record_id:
                if previous_reliable:
                    following = None
                elif next_reliable:
                    previous = None
            self._neighbor_info[ref.record_id] = {
                "previous": previous.summary if previous else None,
                "next": following.summary if following else None,
                "same_group": previous_group or next_group,
                "context_order_reliable": (
                    (previous is None or previous_reliable)
                    and (following is None or next_reliable)
                    and (previous is not None or following is not None)
                ),
            }

    def enrich_issue_context(self, record: EetRecord, issue_context: dict) -> dict:
        result = dict(issue_context)
        result.setdefault("speaker", speaker_of(record))
        result.setdefault("quest", quest_of(record))
        result.setdefault("GRUP", record.identity.grup)
        result.setdefault("EDID", record.identity.edid)
        result.setdefault("CHAMP", record.identity.champ)
        result.setdefault("INDEX", record.identity.index)
        info = self._neighbor_info.get(record.record_id, {})
        if info:
            result.setdefault("previous", info.get("previous"))
            result.setdefault("next", info.get("next"))
            result.setdefault("same_group", info.get("same_group", False))
            result.setdefault("context_order_reliable", info.get("context_order_reliable", False))
        return result

    def next_of(self, record: EetRecord) -> dict | None:
        ref = self._record_refs.get(record.record_id)
        if ref is None:
            return None
        return self._neighbor_info.get(ref.record_id, {}).get("next")

    def summary_of(self, record: EetRecord) -> dict:
        return _summary(record)

    @staticmethod
    def _group_keys(record: EetRecord) -> list[tuple[str, ...]]:
        grup = record.identity.grup.casefold()
        champ = record.identity.champ.casefold()
        edid = record.identity.edid.casefold()
        quest = (quest_of(record) or "").casefold()
        speaker = (speaker_of(record) or "").casefold()
        keys: list[tuple[str, ...]] = []
        if record.identity.form_id and record.identity.champ:
            keys.append(("id", grup, record.identity.form_id.casefold(), champ))
        if edid:
            base = ("edid", grup, champ, edid)
            if quest and speaker:
                keys.append((*base, quest, speaker))
            if quest:
                keys.append((*base, quest))
            keys.append(base)
        if quest and speaker:
            keys.append(("quest_speaker", quest, speaker))
        if quest:
            keys.append(("quest", quest))
        return keys

    def _metadata_neighbor(
        self, ref: _RecordRef, *, before: bool
    ) -> tuple[_RecordRef | None, bool, bool]:
        for key in ref.keys:
            group = self._group_indexes.get(key)
            if group is None:
                continue
            if ref.index is not None:
                position = (
                    bisect_left(group.index_values, ref.index)
                    if before
                    else bisect_right(group.index_values, ref.index)
                )
                candidate_position = position - 1 if before else position
                if 0 <= candidate_position < len(group.by_index):
                    return self._record_refs[group.by_index[candidate_position][2]], True, True
                if group.by_index:
                    continue
            marker = (ref.ordinal, ref.record_id)
            position = (
                bisect_left(group.by_ordinal, marker)
                if before
                else bisect_right(group.by_ordinal, marker)
            )
            candidate_position = position - 1 if before else position
            if 0 <= candidate_position < len(group.by_ordinal):
                return self._record_refs[group.by_ordinal[candidate_position][1]], False, True
        return None, False, False


def _numeric_index(value: str) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None
