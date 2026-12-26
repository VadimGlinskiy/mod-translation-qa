from __future__ import annotations

import pytest
from pydantic import ValidationError

from mod_translation_qa.context.facts import (
    FACT_SOURCE_PRIORITY,
    FactProvenance,
    StructuredFact,
    parse_plot_summary_lines,
    resolve_facts,
)

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def test_allowed_fact_sources_and_priority_order() -> None:
    assert (
        FACT_SOURCE_PRIORITY["user_canon"]
        > FACT_SOURCE_PRIORITY["mod_material"]
        > FACT_SOURCE_PRIORITY["profile_dictionary"]
        > FACT_SOURCE_PRIORITY["eet_context"]
    )
    # Disallowed source (e.g. AI output) must be rejected
    with pytest.raises(ValidationError):
        FactProvenance(
            source_kind="ai_generated",  # type: ignore[arg-type]
            file_path="ai.json",
            section_or_line="L1",
            sha256=_SHA_A,
        )


def test_parse_separates_structured_facts_from_free_notes() -> None:
    summary = """
# Конспект мода
Диана — добрая жрица Мары, кажется она живёт на севере и ненавидит воров.
gender: subject=Diana; attribute=gender; value=female
faction: subject=Diana; attribute=faction; value=Chapel of Mara
event: subject=PortalOpening; participants=Diana, Player; action=opens portal; time_or_order=after stage 20; condition=has Septim
event: action=something incomplete without subject
"""
    facts, notes = parse_plot_summary_lines(
        summary,
        source_kind="mod_material",
        file_path="PLOT_SUMMARY.md",
        sha256=_SHA_A,
        trust_level="structured",
    )
    assert len(facts) == 3
    assert {f.category for f in facts} == {"gender", "faction", "event"}
    # Free prose line and incomplete event line remain strictly in notes
    assert len(notes) == 2
    assert any("Диана — добрая жрица" in n.text for n in notes)
    assert any("incomplete without subject" in n.text for n in notes)

    # Check event payload fields
    event_fact = next(f for f in facts if f.category == "event")
    assert event_fact.event is not None
    assert event_fact.event.participants == ["Diana", "Player"]
    assert event_fact.event.action == "opens portal"
    assert event_fact.event.time_or_order == "after stage 20"
    assert event_fact.event.condition == "has Septim"
    assert event_fact.provenance.file_path == "PLOT_SUMMARY.md"
    assert event_fact.provenance.sha256 == _SHA_A
    assert event_fact.provenance.section_or_line.startswith("L")


def test_resolve_facts_priority_override_and_equal_priority_abstention() -> None:
    f_dict = StructuredFact(
        category="faction",
        subject="Varyn",
        attribute="faction",
        value="Fighters Guild",
        provenance=FactProvenance(
            source_kind="profile_dictionary",
            file_path="factions.yaml",
            section_or_line="L10",
            sha256=_SHA_A,
        ),
    )
    f_canon = StructuredFact(
        category="faction",
        subject="Varyn",
        attribute="faction",
        value="Mages Guild",
        provenance=FactProvenance(
            source_kind="user_canon",
            file_path="canon.md",
            section_or_line="L3",
            sha256=_SHA_B,
            trust_level="confirmed",
        ),
    )
    res_override = resolve_facts([f_dict, f_canon])
    assert len(res_override.resolved) == 1
    assert res_override.resolved[0].value == "Mages Guild"
    assert len(res_override.conflicts) == 0
    assert len(res_override.overridden) == 1

    # Two equally reliable mod_material facts disagree -> abstain from verdict
    f_mod_1 = StructuredFact(
        category="gender",
        subject="Orgur",
        attribute="gender",
        value="female",
        provenance=FactProvenance(
            source_kind="mod_material",
            file_path="notes_a.md",
            section_or_line="L1",
            sha256=_SHA_A,
        ),
    )
    f_mod_2 = StructuredFact(
        category="gender",
        subject="Orgur",
        attribute="gender",
        value="male",
        provenance=FactProvenance(
            source_kind="mod_material",
            file_path="notes_b.md",
            section_or_line="L4",
            sha256=_SHA_B,
        ),
    )
    res_conflict = resolve_facts([f_mod_1, f_mod_2])
    assert res_conflict.resolved == []
    assert len(res_conflict.conflicts) == 1
    assert res_conflict.conflicts[0].abstained is True
    assert set(res_conflict.conflicts[0].values) == {"female", "male"}
