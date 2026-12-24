from __future__ import annotations

from types import SimpleNamespace

from mod_translation_qa.autofix.engine import AutoFixEngine
from mod_translation_qa.autofix.rules import ProposalRejected, build_proposal
from mod_translation_qa.core.models import AutofixLevel, Issue, IssueCategory, Severity


def _issue(*, rule_id: str, suggestion: str | None, start: int | None, end: int | None) -> Issue:
    return Issue(
        record_id="INFO:0001:test:NAME:-1",
        record_ordinal=0,
        analyzer="technical",
        rule_id=rule_id,
        severity=Severity.WARNING,
        category=IssueCategory.TECHNICAL,
        message="test",
        original_fragment="" if start is None or end is None else "",
        suggestion=suggestion,
        fragment_start=start,
        fragment_end=end,
        autofix_level=AutofixLevel.REVIEW if suggestion else AutofixLevel.NONE,
    )


def test_proposal_rejects_an_empty_ambiguous_span(make_record) -> None:
    record = make_record("Hello", "Hello")
    issue = _issue(rule_id="insert_text", suggestion="!", start=2, end=2)

    try:
        build_proposal(issue, record)
    except ProposalRejected as exc:
        assert "empty fragment span is ambiguous" in str(exc)
    else:
        raise AssertionError("ambiguous insertion span was accepted")


def test_autofix_skips_records_with_a_glossary_conflict() -> None:
    suggestion = _issue(rule_id="suggestion", suggestion="correct", start=0, end=1)
    conflict = _issue(rule_id="context_source_conflict", suggestion=None, start=0, end=1)
    qa_result = SimpleNamespace(run_id="run-1", file_sha256="hash", issues=[suggestion, conflict])
    fake_qa = SimpleNamespace(check_file=lambda *args, **kwargs: qa_result)
    engine = AutoFixEngine(qa_engine=fake_qa)  # type: ignore[arg-type]

    result = engine.run("does-not-need-to-exist.xml", mode="safe")

    assert result.status == "no_changes"
    assert result.skipped == 1
    assert "glossary conflict" in result.messages[0]
