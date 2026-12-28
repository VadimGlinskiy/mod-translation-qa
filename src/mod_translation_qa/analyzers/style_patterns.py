"""Mod-level repeated speech constructions and NPC register consistency (QA-E08, QA-E09).

All findings are non-blocking editorial hints with explicit denominators and examples.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from mod_translation_qa.core.models import EetRecord

_OPENER_RE = re.compile(r"^\s*([А-ЯЁа-яё]+(?:\s+[А-ЯЁа-яё]+){1,2})[,\s]", re.UNICODE)
_COLLOQUIAL_RE = re.compile(r"\b(?:чувак|прикольно|блин|фигня|окей|норм|кринж\w*|вайб\w*)\b", re.IGNORECASE)
_FORMAL_RE = re.compile(r"\b(?:осуществляется|производится|надлежащим\s+образом|в\s+целях|в\s+связи\s+с\s+тем\s+что)\b", re.IGNORECASE)


@dataclass(slots=True)
class ModStyleFinding:
    rule_id: str
    label: str
    count: int
    denominator: int
    message: str
    examples: list[str] = field(default_factory=list)
    blocking: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "label": self.label,
            "count": self.count,
            "denominator": self.denominator,
            "message": self.message,
            "examples": self.examples,
            "blocking": self.blocking,
        }


def find_repeated_openers(
    records: list[EetRecord],
    *,
    min_count: int = 4,
    max_examples: int = 5,
) -> list[ModStyleFinding]:
    """Detect repeated 2-3 word sentence openers across distinct ORIGINAL lines (QA-E08).

    Duplicate copies of the same ORIGINAL are collapsed so 10 copies of one line
    never produce a mod-wide style warning.
    """
    seen_originals: set[str] = set()
    buckets: dict[str, list[str]] = defaultdict(list)
    distinct_count = 0

    for rec in records:
        if rec.identity.grup != "INFO" or not rec.translation.strip():
            continue
        orig_key = " ".join(rec.original.split()).casefold()
        if not orig_key or orig_key in seen_originals:
            continue
        seen_originals.add(orig_key)
        distinct_count += 1
        match = _OPENER_RE.match(rec.translation)
        if match is None:
            continue
        opener = " ".join(match.group(1).split()).casefold()
        if len(opener) >= 6:
            buckets[opener].append(rec.record_id)

    findings: list[ModStyleFinding] = []
    for opener, ids in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(ids) < min_count:
            continue
        findings.append(
            ModStyleFinding(
                rule_id="repeated_speech_opener",
                label=opener,
                count=len(ids),
                denominator=distinct_count,
                message=(
                    f"Повторяющееся начало реплик «{opener}»: {len(ids)} из {distinct_count} "
                    "уникальных реплик"
                ),
                examples=ids[:max_examples],
            )
        )
    return findings


def check_npc_speech_register(
    records: list[EetRecord],
) -> list[ModStyleFinding]:
    """Flag clear formal vs colloquial register shifts for the same confirmed speaker (QA-E09).

    Never infers speech norms from gender, race, or profession.
    """
    by_speaker: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"formal": [], "colloquial": []})
    for rec in records:
        if rec.identity.grup != "INFO" or not rec.translation.strip():
            continue
        speaker = (rec.perso or rec.fields.get("speaker") or "").strip()
        if not speaker:
            continue
        is_formal = bool(_FORMAL_RE.search(rec.translation))
        is_colloq = bool(_COLLOQUIAL_RE.search(rec.translation))
        if is_formal and not is_colloq:
            by_speaker[speaker]["formal"].append(rec.record_id)
        elif is_colloq and not is_formal:
            by_speaker[speaker]["colloquial"].append(rec.record_id)

    findings: list[ModStyleFinding] = []
    for speaker, buckets in sorted(by_speaker.items()):
        if buckets["formal"] and buckets["colloquial"]:
            total = len(buckets["formal"]) + len(buckets["colloquial"])
            findings.append(
                ModStyleFinding(
                    rule_id="npc_register_shift",
                    label=speaker,
                    count=total,
                    denominator=total,
                    message=(
                        f"Смена регистра речи у NPC '{speaker}': "
                        f"канцеляризм ({len(buckets['formal'])}) и сленг ({len(buckets['colloquial'])})"
                    ),
                    examples=(buckets["formal"][:2] + buckets["colloquial"][:2]),
                )
            )
    return findings
