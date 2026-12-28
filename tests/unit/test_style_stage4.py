from __future__ import annotations

from mod_translation_qa.core.models import (
    Actionability,
    AutofixLevel,
    ConfidenceLevel,
    Issue,
    IssueCategory,
    ReviewStatus,
    Severity,
)
from mod_translation_qa.core.protocol import build_agent_envelope
from mod_translation_qa.core.review_batch import group_issues_by_root_cause
from mod_translation_qa.reports.html_report import _RULE_LABELS


def test_qa_e11_style_batch_grouping_and_non_blocking_envelope() -> None:
    issues = [
        Issue(
            issue_id=f"s_{i}",
            record_id=f"INFO:0000{i:04X}:D:NAM1:1",
            analyzer="style",
            rule_id="anachronism_hint",
            severity=Severity.INFO,
            category=IssueCategory.STYLE,
            message="Возможный анахронизм: «впереди паровоза»",
            original_fragment="впереди паровоза",
            confidence=0.45,
            autofix_level=AutofixLevel.NONE,
            confidence_level=ConfidenceLevel.LOW,
            review_status=ReviewStatus.NEEDS_REVIEW,
            actionability=Actionability.REVIEW_ONLY,
            blocking=False,
        )
        for i in range(20)
    ]
    groups = group_issues_by_root_cause(issues)
    assert len(groups) == 1
    assert groups[0].count == 20

    env = build_agent_envelope(ok=True, command="style-review", issues=issues)
    assert env["confirmed_errors"] == []
    assert len(env["needs_review"]) == 20
    assert all(item["blocking"] is False for item in env["needs_review"])


def test_qa_e12_html_rule_labels_present() -> None:
    for rule_id in (
        "anachronism_hint",
        "modern_slang_hint",
        "calque_hint",
        "contextual_register_hint",
    ):
        assert rule_id in _RULE_LABELS
        assert _RULE_LABELS[rule_id].strip()
