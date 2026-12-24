from __future__ import annotations

from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.core.models import Severity


def test_analyzer_issue_carries_stable_record_locator_and_text(context, make_record) -> None:
    record = make_record("A source line.", "A source line.", edid="stable_record")

    issues = list(TechnicalAnalyzer().analyze(record, context))

    assert issues
    issue = next(item for item in issues if item.severity == Severity.WARNING)
    assert issue.record_id == record.record_id
    assert issue.record_uid == record.record_uid
    assert issue.original_text == record.original
    assert issue.translated_text == record.translation
    assert issue.analyzer and issue.rule_id and issue.severity
    assert 0.0 <= issue.confidence <= 1.0
    assert isinstance(issue.evidence, list)
    assert isinstance(issue.context, dict)
