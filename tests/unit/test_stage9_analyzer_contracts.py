from __future__ import annotations

from mod_translation_qa.analyzers.semantic import SemanticAnalyzer
from mod_translation_qa.analyzers.style import StyleAnalyzer


def test_fast_semantic_findings_cite_both_text_fields(context, make_record) -> None:
    record = make_record(
        "The gate is not open. Leave now. Tell the guard.",
        "Ворота открыты.",
    )

    issues = list(SemanticAnalyzer().analyze(record, context))

    assert {issue.rule_id for issue in issues} >= {"negation_lost", "possible_omission"}
    assert all(issue.evidence == ["ORIGINAL", "TRADUIT"] for issue in issues)


def test_style_recommendations_have_no_autofix_level(context, make_record) -> None:
    record = make_record("Wait.", "Быстро быстро, иди.")

    issues = list(StyleAnalyzer().analyze(record, context))

    repeated = next(issue for issue in issues if issue.rule_id == "repeated_word")
    assert repeated.severity.value == "warning"
    assert repeated.autofix_level.value == "none"


def test_style_accepts_a_clean_short_sentence(context, make_record) -> None:
    record = make_record("Go home quickly.", "Быстро иди домой.")

    assert list(StyleAnalyzer().analyze(record, context)) == []


def test_semantic_analyzer_accepts_preserved_numbers_negation_and_sentences(context, make_record) -> None:
    record = make_record(
        "You have 3 keys. Do not lose them!",
        "У тебя 3 ключа. Не потеряй их!",
    )

    assert list(SemanticAnalyzer().analyze(record, context)) == []
