from __future__ import annotations

from collections import Counter

from mod_translation_qa.core.models import Issue, IssueSummary, QaStatus, Severity

_SEVERITY_WEIGHT = {
    Severity.CRITICAL: 25.0,
    Severity.ERROR: 10.0,
    Severity.WARNING: 3.0,
    Severity.INFO: 0.5,
}


def summarize(issues: list[Issue], *, records_checked: int) -> IssueSummary:
    by_severity = Counter(i.severity.value for i in issues)
    by_category = Counter(i.category.value for i in issues)
    by_analyzer = Counter(i.analyzer for i in issues)
    return IssueSummary(
        total=len(issues),
        by_severity=dict(by_severity),
        by_category=dict(by_category),
        by_analyzer=dict(by_analyzer),
        autofix_safe=sum(1 for i in issues if i.autofix_level.value == "safe"),
        autofix_review=sum(1 for i in issues if i.autofix_level.value == "review"),
        autofix_ai=sum(1 for i in issues if i.autofix_level.value == "ai"),
        records_checked=records_checked,
        records_with_issues=len({i.record_ordinal for i in issues if i.record_ordinal >= 0}),
    )


def score_issues(issues: list[Issue]) -> float:
    penalty = sum(_SEVERITY_WEIGHT.get(i.severity, 0.0) for i in issues)
    return max(0.0, 100.0 - penalty)


def qa_status(
    issues: list[Issue],
    *,
    analyzer_errors: list[str],
    interrupted: bool = False,
    records_seen: int | None = None,
    records_checked: int | None = None,
    complete_check: bool = True,
) -> QaStatus:
    if interrupted:
        return QaStatus.ERROR
    if records_seen is not None and records_seen == 0:
        return QaStatus.ERROR
    severities = Counter(i.severity for i in issues)
    if severities[Severity.CRITICAL]:
        return QaStatus.FAILED
    if severities[Severity.ERROR]:
        return QaStatus.ISSUES_FOUND
    if any(i.autofix_level.value in {"review", "ai"} and i.severity in {Severity.WARNING, Severity.ERROR} for i in issues):
        return QaStatus.REVIEW_REQUIRED
    if severities[Severity.WARNING]:
        return QaStatus.PASSED_WITH_WARNINGS
    if analyzer_errors and not issues:
        return QaStatus.ERROR
    if not complete_check or (records_checked is not None and records_checked == 0 and not issues):
        return QaStatus.PASSED_WITH_WARNINGS
    return QaStatus.PASSED
