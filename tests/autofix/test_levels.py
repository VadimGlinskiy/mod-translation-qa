from __future__ import annotations

import pytest

from mod_translation_qa.autofix.rules import eligible, mode_max_level
from mod_translation_qa.core.models import AutofixLevel, Issue, IssueCategory, Severity


def _issue(level: AutofixLevel) -> Issue:
    return Issue(
        record_id="INFO:0001:test:NAME:-1",
        analyzer="technical",
        rule_id="test_rule",
        severity=Severity.WARNING,
        category=IssueCategory.TECHNICAL,
        message="test",
        original_fragment="a",
        suggestion="b",
        fragment_start=0,
        fragment_end=1,
        autofix_level=level,
    )


@pytest.mark.parametrize(
    ("mode", "allowed"),
    [
        ("safe", {AutofixLevel.SAFE}),
        ("review", {AutofixLevel.SAFE, AutofixLevel.REVIEW}),
        ("ai", {AutofixLevel.SAFE, AutofixLevel.REVIEW, AutofixLevel.AI}),
        ("all", {AutofixLevel.SAFE, AutofixLevel.REVIEW, AutofixLevel.AI}),
    ],
)
def test_mode_never_applies_a_higher_level(mode: str, allowed: set[AutofixLevel]) -> None:
    for level in AutofixLevel:
        assert eligible(_issue(level), mode) is (level in allowed)


def test_unknown_mode_is_rejected_instead_of_falling_back_to_safe() -> None:
    with pytest.raises(ValueError, match="unknown AutoFix mode"):
        mode_max_level("everything")
