from __future__ import annotations

import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

FactSourceKind = Literal[
    "user_canon",
    "mod_material",
    "profile_dictionary",
    "eet_context",
]

# Higher integer = higher trust/priority when resolving conflicting facts.
FACT_SOURCE_PRIORITY: dict[FactSourceKind, int] = {
    "user_canon": 4,
    "mod_material": 3,
    "profile_dictionary": 2,
    "eet_context": 1,
}

TrustLevel = Literal["confirmed", "structured", "unconfirmed"]

FactCategory = Literal[
    "character",
    "name_variant",
    "gender",
    "role",
    "faction",
    "relation",
    "item",
    "location",
    "quest_state",
    "event",
]

_STRUCTURED_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?P<category>character|name_variant|gender|role|faction|relation|item|location|quest_state|event)\s*:\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)


class FactProvenance(BaseModel):
    """Required provenance metadata for every structured fact (Stage 11.1)."""

    source_kind: FactSourceKind
    file_path: str
    section_or_line: str
    sha256: str = Field(min_length=8)
    trust_level: TrustLevel = "structured"

    @property
    def priority(self) -> int:
        return FACT_SOURCE_PRIORITY[self.source_kind]


class EventPayload(BaseModel):
    """Explicitly structured details for an event fact."""

    participants: list[str] = Field(default_factory=list)
    action: str = ""
    time_or_order: str | None = None
    condition: str | None = None


class StructuredFact(BaseModel):
    """Single verifiable, explicitly marked lore/plot fact."""

    category: FactCategory
    subject: str
    attribute: str
    value: str
    event: EventPayload | None = None
    provenance: FactProvenance

    def conflict_key(self) -> tuple[str, str, str]:
        return (
            self.category,
            self.subject.strip().casefold(),
            self.attribute.strip().casefold(),
        )


class FreeNote(BaseModel):
    """Unstructured prose note kept separate so no facts are inferred from it."""

    text: str
    file_path: str
    line_number: int
    sha256: str


class FactConflict(BaseModel):
    """Conflict between equally reliable sources; verifier must abstain from verdict."""

    key: tuple[str, str, str]
    values: list[str]
    facts: list[StructuredFact]
    abstained: bool = True
    message: str


class FactResolution(BaseModel):
    """Result of resolving a collection of structured facts by source priority."""

    resolved: list[StructuredFact] = Field(default_factory=list)
    conflicts: list[FactConflict] = Field(default_factory=list)
    overridden: list[StructuredFact] = Field(default_factory=list)


def _parse_kv_body(body: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for part in body.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip().casefold()
        val = v.strip()
        if key and val:
            pairs[key] = val
    return pairs


def parse_plot_summary_lines(
    text: str,
    *,
    source_kind: FactSourceKind,
    file_path: str,
    sha256: str,
    trust_level: TrustLevel = "structured",
) -> tuple[list[StructuredFact], list[FreeNote]]:
    """
    Split markdown/text plot summary into:
      - explicitly marked StructuredFact entries (`category: subject=...; attribute=...; value=...`)
      - plain FreeNote prose lines (no gender/faction/event/relation is inferred from prose).
    """
    if source_kind not in FACT_SOURCE_PRIORITY:
        raise ValueError(f"Unsupported fact source_kind: {source_kind!r}")

    facts: list[StructuredFact] = []
    notes: list[FreeNote] = []

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _STRUCTURED_LINE_RE.match(line)
        if not match:
            notes.append(
                FreeNote(text=line, file_path=file_path, line_number=lineno, sha256=sha256)
            )
            continue

        category: FactCategory = match.group("category").casefold()  # type: ignore[assignment]
        kv = _parse_kv_body(match.group("body"))
        subject = kv.get("subject", "")
        if not subject:
            # Missing explicit subject -> keep as free note rather than guessing
            notes.append(
                FreeNote(text=line, file_path=file_path, line_number=lineno, sha256=sha256)
            )
            continue

        provenance = FactProvenance(
            source_kind=source_kind,
            file_path=file_path,
            section_or_line=f"L{lineno}",
            sha256=sha256,
            trust_level=trust_level,
        )

        event_payload: EventPayload | None = None
        if category == "event":
            action = kv.get("action", "")
            raw_parts = kv.get("participants", "")
            participants = [p.strip() for p in raw_parts.split(",") if p.strip()]
            event_payload = EventPayload(
                participants=participants,
                action=action,
                time_or_order=kv.get("time_or_order"),
                condition=kv.get("condition"),
            )
            value = kv.get("value") or action
            attribute = kv.get("attribute") or "event"
        else:
            attribute = kv.get("attribute") or category
            value = kv.get("value", "")

        if not value:
            notes.append(
                FreeNote(text=line, file_path=file_path, line_number=lineno, sha256=sha256)
            )
            continue

        facts.append(
            StructuredFact(
                category=category,
                subject=subject,
                attribute=attribute,
                value=value,
                event=event_payload,
                provenance=provenance,
            )
        )

    return facts, notes


def resolve_facts(facts: list[StructuredFact]) -> FactResolution:
    """
    Resolve facts by (category, subject, attribute) using FACT_SOURCE_PRIORITY.
    If equally reliable top-priority sources contradict each other, record a FactConflict
    and abstain from emitting a winning fact.
    """
    groups: dict[tuple[str, str, str], list[StructuredFact]] = defaultdict(list)
    for fact in facts:
        groups[fact.conflict_key()].append(fact)

    resolution = FactResolution()
    for key in sorted(groups):
        candidates = groups[key]
        max_prio = max(f.provenance.priority for f in candidates)
        top = [f for f in candidates if f.provenance.priority == max_prio]
        lower = [f for f in candidates if f.provenance.priority < max_prio]

        distinct_values: dict[str, StructuredFact] = {}
        for f in top:
            norm = f.value.strip().casefold()
            if norm not in distinct_values:
                distinct_values[norm] = f

        if len(distinct_values) > 1:
            resolution.conflicts.append(
                FactConflict(
                    key=key,
                    values=sorted(f.value for f in distinct_values.values()),
                    facts=top,
                    abstained=True,
                    message=(
                        f"Конфликт равнонадёжных источников для {key[0]}:{key[1]}.{key[2]}: "
                        f"{', '.join(sorted(f.value for f in distinct_values.values()))} — вердикт отложен"
                    ),
                )
            )
            resolution.overridden.extend(lower)
        else:
            winner = next(iter(distinct_values.values()))
            resolution.resolved.append(winner)
            resolution.overridden.extend(lower)

    return resolution
