from __future__ import annotations

from mod_translation_qa.autofix.validator import validate
from mod_translation_qa.core.models import AutofixLevel, FixProposal


def test_autofix_validator_rejects_placeholder_case_changes(profile, make_record) -> None:
    record = make_record("Hello %PCName.", "Hello %PCName.")
    proposal = FixProposal(
        issue_id="issue-1",
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer="technical",
        rule_id="test_change_prefix",
        level=AutofixLevel.REVIEW,
        confidence=1.0,
        fragment_start=0,
        fragment_end=5,
        before_fragment="Hello",
        after_fragment="Hi",
        before_text=record.translation,
        after_text="Hi %pcname.",
    )

    valid, reason = validate(proposal, record, profile)

    assert not valid
    assert reason == "replacement changes placeholders"


def test_safe_level_only_allows_approved_local_punctuation_fix(profile, make_record) -> None:
    record = make_record("Hello !", "Hello !")
    proposal = FixProposal(
        issue_id="issue-2",
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer="technical",
        rule_id="space_before_punctuation",
        level=AutofixLevel.SAFE,
        confidence=0.99,
        fragment_start=5,
        fragment_end=7,
        before_fragment=" !",
        after_fragment="!",
        before_text=record.translation,
        after_text="Hello!",
    )

    valid, reason = validate(proposal, record, profile)

    assert valid, reason


def test_safe_level_rejects_an_unapproved_rule(profile, make_record) -> None:
    record = make_record("Hello", "Hello")
    proposal = FixProposal(
        issue_id="issue-3",
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer="technical",
        rule_id="unknown_safe_rule",
        level=AutofixLevel.SAFE,
        confidence=1.0,
        fragment_start=0,
        fragment_end=5,
        before_fragment="Hello",
        after_fragment="Hi",
        before_text=record.translation,
        after_text="Hi",
    )

    valid, reason = validate(proposal, record, profile)

    assert not valid
    assert reason == "SAFE level is limited to approved local rules"
