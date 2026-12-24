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
        fragment_end=len(record.translation),
        before_fragment=record.translation,
        after_fragment="Hi %pcname.",
        before_text=record.translation,
        after_text="Hi %pcname.",
    )

    valid, reason = validate(proposal, record, profile)

    assert not valid
    assert reason == "replacement overlaps a tag or placeholder"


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


def test_validator_rejects_a_proposal_whose_result_exceeds_its_local_span(profile, make_record) -> None:
    record = make_record("<B>bold</B><I>italic</I>", "<B>bold</B><I>italic</I>")
    proposal = FixProposal(
        issue_id="issue-4",
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer="style",
        rule_id="test_mutate_tags_outside_span",
        level=AutofixLevel.REVIEW,
        confidence=0.8,
        fragment_start=3,
        fragment_end=16,
        before_fragment="bold</B><I>it",
        after_fragment="bold</I><B>it",
        before_text=record.translation,
        after_text="<I>bold</I><B>italic</B>",
    )

    valid, reason = validate(proposal, record, profile)

    assert not valid
    assert reason == "replacement does not match the declared local span"
