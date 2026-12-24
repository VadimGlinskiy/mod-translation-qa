from __future__ import annotations

from mod_translation_qa.analyzers.syntax import SyntaxAnalyzer


def test_syntax_reports_unbalanced_pairs_and_repeated_punctuation(context, make_record) -> None:
    record = make_record("Hello, friend.", "Привет,, друг (сейчас.")

    issues = list(SyntaxAnalyzer().analyze(record, context))

    assert {issue.rule_id for issue in issues} == {"unbalanced_pair", "repeated_punctuation"}


def test_syntax_accepts_balanced_pairs_and_normal_punctuation(context, make_record) -> None:
    record = make_record("We can talk later.", "Поговорим («позже»), друг.")

    assert list(SyntaxAnalyzer().analyze(record, context)) == []
