from __future__ import annotations

from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.core.models import Severity
from mod_translation_qa.parsers.format_tokens import placeholder_tokens


def _placeholder_issues(record, context):
    return [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id.startswith("placeholder")
    ]


def test_tokenizer_recognizes_format_and_game_placeholders(profile) -> None:
    text = "%s %d %.0f %PCName {0} <Alias=Greeting>"

    assert placeholder_tokens(text, profile.rules.placeholder_patterns) == [
        "%s",
        "%d",
        "%.0f",
        "%PCName",
        "{0}",
        "<Alias=Greeting>",
    ]


def test_placeholder_order_can_change_without_mismatch(context, make_record) -> None:
    record = make_record("Use %s with %d.", "Use %d with %s.")

    assert _placeholder_issues(record, context) == []


def test_placeholder_case_is_an_exact_value_mismatch(context, make_record) -> None:
    record = make_record("Hello %PCName.", "Hello %pcname.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_placeholder_occurrence_counts_must_match(context, make_record) -> None:
    record = make_record("Use %s, then %s.", "Use %s.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_numbered_brace_placeholders_are_checked(context, make_record) -> None:
    record = make_record("Hello {0}, you have {1} items.", "Hello {0}.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_builtin_placeholders_work_without_profile_patterns() -> None:
    text = "%s %d %.0f %PCName {0} <Alias=Greeting>"

    assert placeholder_tokens(text, []) == [
        "%s", "%d", "%.0f", "%PCName", "{0}", "<Alias=Greeting>"
    ]


def test_placeholder_types_must_match(context, make_record) -> None:
    record = make_record("Use %s.", "Use %d.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR
