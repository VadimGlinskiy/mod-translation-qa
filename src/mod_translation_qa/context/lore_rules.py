from __future__ import annotations

from typing import Literal

from mod_translation_qa.analyzers.base import make_issue
from mod_translation_qa.context.facts import FactConflict, FactResolution, StructuredFact
from mod_translation_qa.core.models import AutofixLevel, EetRecord, Issue, IssueCategory, Severity

LoreDiscrepancyRuleId = Literal[
    "entity_or_faction_substitution",
    "speaker_addressee_mismatch",
    "gender_change",
    "relation_change",
    "item_or_location_change",
    "quest_state_change",
    "causal_temporal_change",
    "added_unconfirmed_fact",
    "lost_confirmed_fact",
]

LORE_DISCREPANCY_RULES: dict[LoreDiscrepancyRuleId, str] = {
    "entity_or_faction_substitution": "Подмена сущности или фракции",
    "speaker_addressee_mismatch": "Неверный говорящий или адресат",
    "gender_change": "Изменение пола персонажа",
    "relation_change": "Изменение отношения между персонажами/фракциями",
    "item_or_location_change": "Подмена предмета или локации",
    "quest_state_change": "Изменение квестового состояния",
    "causal_temporal_change": "Нарушение причинно-временной связи",
    "added_unconfirmed_fact": "Добавлен неподтверждённый факт",
    "lost_confirmed_fact": "Потерян подтверждённый факт",
}

# Event and quest_state rules are intentionally separated from base context_plot entity/attribute checks.
SEPARATE_CALIBRATION_RULES: frozenset[LoreDiscrepancyRuleId] = frozenset({
    "quest_state_change",
    "causal_temporal_change",
    "added_unconfirmed_fact",
    "lost_confirmed_fact",
})


def format_fact_source(fact: StructuredFact) -> str:
    p = fact.provenance
    return f"{p.source_kind}:{p.file_path}:{p.section_or_line} (sha256:{p.sha256[:12]})"


def make_lore_discrepancy_issue(
    record: EetRecord,
    *,
    rule_id: LoreDiscrepancyRuleId,
    fact: StructuredFact,
    original_quote: str,
    translated_quote: str,
    explanation: str,
    severity: Severity = Severity.INFO,
    confidence: float = 0.6,
    resolution: FactResolution | None = None,
    ambiguous_candidates: int = 1,
) -> Issue | None:
    """
    Build an advisory lore-discrepancy issue with mandatory verifiable evidence.
    Returns None (abstains) when:
      - fact is unconfirmed,
      - entity/subject match is ambiguous (ambiguous_candidates > 1),
      - there is an unresolved conflict between equally reliable sources for this fact key.
    Raises ValueError if quotes or source are missing (bare "нарушен лор" is forbidden).
    """
    if rule_id not in LORE_DISCREPANCY_RULES:
        raise ValueError(f"Unknown lore discrepancy rule_id: {rule_id!r}")

    # Abstain on unconfirmed facts or ambiguous entity references
    if fact.provenance.trust_level == "unconfirmed":
        return None
    if ambiguous_candidates != 1:
        return None

    # Abstain when equally reliable sources conflict on this fact
    if resolution is not None:
        key = fact.conflict_key()
        if any(c.key == key and c.abstained for c in resolution.conflicts):
            return None

    orig_q = original_quote.strip()
    trad_q = translated_quote.strip()
    expl = explanation.strip()
    if not orig_q or not trad_q or not expl:
        raise ValueError("Lore discrepancy issue requires exact ORIGINAL quote, TRADUIT quote, and explanation")
    if "нарушен лор" in expl.casefold():
        raise ValueError("Vague 'нарушен лор' message without verifiable evidence is forbidden")

    # Never elevate heuristic/lore advisory checks to blocking ERROR and never autofix
    capped_severity = Severity.WARNING if severity == Severity.ERROR else severity
    source_ref = format_fact_source(fact)
    label = LORE_DISCREPANCY_RULES[rule_id]
    message = (
        f"Подсказка ({label}): {expl} "
        f"| ORIGINAL: «{orig_q}» | TRADUIT: «{trad_q}» | Источник факта: {source_ref}"
    )

    return make_issue(
        record,
        analyzer="context_plot_lore",
        rule_id=rule_id,
        severity=capped_severity,
        category=IssueCategory.SEMANTIC,
        message=message,
        original_fragment=trad_q,
        confidence=min(max(confidence, 0.0), 0.9),
        autofix_level=AutofixLevel.NONE,
        source=fact.provenance.source_kind,
        evidence=[source_ref, f"record:{record.record_id}"],
        context={
            "fact_category": fact.category,
            "fact_subject": fact.subject,
            "fact_attribute": fact.attribute,
            "expected_value": fact.value,
            "fact_source": source_ref,
            "fact_trust_level": fact.provenance.trust_level,
            "original_quote": orig_q,
            "translated_quote": trad_q,
            "requires_human_review": True,
            "separate_calibration": rule_id in SEPARATE_CALIBRATION_RULES,
        },
    )
