"""Project dictionary candidate collector (QA-A04).

Collects candidate proper nouns, entity names, locations, and factions from
named game records and canonical glossary entries. Candidates are kept distinct
from confirmed dictionary entries so typos are never blindly whitelisted.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from mod_translation_qa.core.models import EetRecord

_ENTITY_NAME_FIELDS = frozenset({
    "NPC_.FULL",
    "CREA.FULL",
    "FACT.FULL",
    "LCTN.FULL",
    "CELL.FULL",
    "WRLD.FULL",
    "CLAS.FULL",
    "RACE.FULL",
    "WEAP.FULL",
    "ARMO.FULL",
})

_WORD_RE = re.compile(r"[А-ЯЁа-яё][А-ЯЁа-яё\-']+")


@dataclass(slots=True)
class ProjectDictionaryCandidates:
    """Candidate tokens extracted from a mod project (not unconditionally approved)."""

    terms: dict[str, set[str]] = field(default_factory=dict)  # normalized token -> sources
    confirmed: set[str] = field(default_factory=set)

    def add_candidate(self, token: str, source: str, *, confirmed: bool = False) -> None:
        cleaned = token.strip().casefold()
        if len(cleaned) < 2:
            return
        self.terms.setdefault(cleaned, set()).add(source)
        if confirmed:
            self.confirmed.add(cleaned)

    def is_candidate(self, token: str) -> bool:
        return token.strip().casefold() in self.terms

    def is_confirmed(self, token: str) -> bool:
        return token.strip().casefold() in self.confirmed

    def to_sorted_dict(self) -> dict[str, object]:
        return {
            "confirmed": sorted(self.confirmed),
            "candidates": {k: sorted(v) for k, v in sorted(self.terms.items())},
        }


def collect_project_dictionary_candidates(
    records: Iterable[EetRecord],
    *,
    glossary_terms: Iterable[str] = (),
) -> ProjectDictionaryCandidates:
    """Extract proper-name and terminology candidates from project records and glossary."""
    result = ProjectDictionaryCandidates()
    for term in glossary_terms:
        for match in _WORD_RE.findall(term):
            result.add_candidate(match, "glossary", confirmed=True)
    for rec in records:
        field_name = f"{rec.identity.grup}.{rec.identity.champ}"
        if field_name not in _ENTITY_NAME_FIELDS:
            continue
        text = rec.translation.strip()
        if not text:
            continue
        is_confirmed = str(rec.status or "").strip() in {"1", "2", "100"}
        for match in _WORD_RE.findall(text):
            if match[0].isupper() or len(match) >= 4:
                result.add_candidate(match, field_name, confirmed=is_confirmed)
    return result
