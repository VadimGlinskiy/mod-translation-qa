from __future__ import annotations

import pytest

from mod_translation_qa.context.facts import FactConflict, FactProvenance, FactResolution, StructuredFact
from mod_translation_qa.context.lore_rules import (
    LORE_DISCREPANCY_RULES,
    SEPARATE_CALIBRATION_RULES,
    make_lore_discrepancy_issue,
)
from mod_translation_qa.core.models import AutofixLevel, EetRecord, RecordIdentity, Severity

_SHA = "c" * 64


def _record(orig: str = "Diana is a priestess of Mara.", trad: str = "Диана — жрица Дибеллы.") -> EetRecord:
    return EetRecord(
        ordinal=1,
        identity=RecordIdentity(grup="INFO", form_id="01000001", edid="DianaTopic", champ="NAM1", index="1"),
        original=orig,
        translation=trad,
        status="50",
        comment="",
        idstexte="",
        icon="",
        perso="",
        fields={"GRUP": "INFO", "ID": "01000001", "EDID": "DianaTopic", "CHAMP": "NAM1", "INDEX": "1", "ORIGINAL": orig, "TRADUIT": trad},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
    )


def _fact(*, trust_level: str = "confirmed", category: str = "faction", subject: str = "Diana", value: str = "Chapel of Mara") -> StructuredFact:
    return StructuredFact(
        category=category,  # type: ignore[arg-type]
        subject=subject,
        attribute=category,
        value=value,
        provenance=FactProvenance(
            source_kind="user_canon",
            file_path="canon.md",
            section_or_line="L12",
            sha256=_SHA,
            trust_level=trust_level,  # type: ignore[arg-type]
        ),
    )


def test_lore_discrepancy_taxonomy_covers_all_required_types() -> None:
    expected = {
        "entity_or_faction_substitution",
        "speaker_addressee_mismatch",
        "gender_change",
        "relation_change",
        "item_or_location_change",
        "quest_state_change",
        "causal_temporal_change",
        "added_unconfirmed_fact",
        "lost_confirmed_fact",
    }
    assert set(LORE_DISCREPANCY_RULES.keys()) == expected
    assert "quest_state_change" in SEPARATE_CALIBRATION_RULES
    assert "causal_temporal_change" in SEPARATE_CALIBRATION_RULES


def test_lore_issue_includes_quotes_source_and_caps_error_to_warning() -> None:
    issue = make_lore_discrepancy_issue(
        _record(),
        rule_id="entity_or_faction_substitution",
        fact=_fact(),
        original_quote="priestess of Mara",
        translated_quote="жрица Дибеллы",
        explanation="ожидалась фракция Chapel of Mara вместо Дибеллы",
        severity=Severity.ERROR,  # must be capped to non-blocking WARNING
    )
    assert issue is not None
    assert issue.severity == Severity.WARNING
    assert issue.autofix_level == AutofixLevel.NONE
    assert issue.context["requires_human_review"] is True
    assert "priestess of Mara" in issue.message
    assert "жрица Дибеллы" in issue.message
    assert "canon.md:L12" in issue.message


def test_lore_issue_abstains_on_conflict_ambiguity_and_unconfirmed_fact() -> None:
    fact = _fact()
    conflict_res = FactResolution(
        conflicts=[
            FactConflict(
                key=fact.conflict_key(),
                values=["Chapel of Mara", "Chapel of Dibella"],
                facts=[fact],
                abstained=True,
                message="conflict",
            )
        ]
    )
    assert (
        make_lore_discrepancy_issue(
            _record(),
            rule_id="entity_or_faction_substitution",
            fact=fact,
            original_quote="priestess of Mara",
            translated_quote="жрица Дибеллы",
            explanation="ожидалась Chapel of Mara",
            resolution=conflict_res,
        )
        is None
    )
    assert (
        make_lore_discrepancy_issue(
            _record(),
            rule_id="entity_or_faction_substitution",
            fact=fact,
            original_quote="priestess of Mara",
            translated_quote="жрица Дибеллы",
            explanation="ожидалась Chapel of Mara",
            ambiguous_candidates=2,
        )
        is None
    )
    assert (
        make_lore_discrepancy_issue(
            _record(),
            rule_id="entity_or_faction_substitution",
            fact=_fact(trust_level="unconfirmed"),
            original_quote="priestess of Mara",
            translated_quote="жрица Дибеллы",
            explanation="ожидалась Chapel of Mara",
        )
        is None
    )


def test_vague_lore_message_and_missing_quotes_are_forbidden() -> None:
    with pytest.raises(ValueError, match="нарушен лор"):
        make_lore_discrepancy_issue(
            _record(),
            rule_id="entity_or_faction_substitution",
            fact=_fact(),
            original_quote="priestess of Mara",
            translated_quote="жрица Дибеллы",
            explanation="нарушен лор",
        )
    with pytest.raises(ValueError, match="quote"):
        make_lore_discrepancy_issue(
            _record(),
            rule_id="entity_or_faction_substitution",
            fact=_fact(),
            original_quote="",
            translated_quote="жрица Дибеллы",
            explanation="ожидалась Chapel of Mara",
        )
