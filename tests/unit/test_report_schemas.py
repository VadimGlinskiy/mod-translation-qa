from __future__ import annotations

import pytest
from pydantic import ValidationError

from mod_translation_qa.core.models import (
    AutofixLevel,
    DocumentInfoModel,
    FixProposal,
    Issue,
    IssueCategory,
    QaRunResult,
    QaStatus,
    RunHistoryEntry,
    Severity,
)


def test_issue_fix_proposal_and_history_schemas_include_version() -> None:
    issue = Issue(
        record_id="INFO:0001:item:NAME:-1",
        analyzer="technical",
        rule_id="placeholder_mismatch",
        severity=Severity.ERROR,
        category=IssueCategory.TECHNICAL,
        message="Метка потеряна",
    )
    fix = FixProposal(
        issue_id=issue.issue_id,
        record_ordinal=0,
        record_id=issue.record_id,
        analyzer=issue.analyzer,
        rule_id=issue.rule_id,
        level=AutofixLevel.REVIEW,
        confidence=0.8,
        fragment_start=0,
        fragment_end=1,
        before_fragment="x",
        after_fragment="y",
        before_text="x",
        after_text="y",
    )
    history = RunHistoryEntry(
        run_id="run-1",
        file_sha256="0" * 64,
        engine_version="0.1.0",
        profile_id="morrowind",
        profile_version="1.0.0",
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=1.0,
        status=QaStatus.PASSED,
        score=100.0,
        issue_count=1,
    )
    report = QaRunResult(
        engine_version="0.1.0",
        profile_id="morrowind",
        profile_version="1.0.0",
        file_path="test.xml",
        file_sha256="0" * 64,
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=1.0,
        document=DocumentInfoModel(
            path="test.xml",
            size_bytes=1,
            encoding="utf-8",
            bom=False,
            newline="\n",
            record_count=1,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED,
        score=100.0,
    )

    assert report.model_dump()["schema_version"] == "1.0"
    assert issue.model_dump()["schema_version"] == "1.0"
    assert fix.model_dump()["schema_version"] == "1.0"
    assert history.model_dump()["schema_version"] == "1.0"
    assert "schema_version" in Issue.model_json_schema()["properties"]
    assert "schema_version" in FixProposal.model_json_schema()["properties"]
    assert "schema_version" in QaRunResult.model_json_schema()["properties"]


def test_versioned_schemas_reject_unknown_fields_and_invalid_confidence() -> None:
    with pytest.raises(ValidationError):
        Issue(
            record_id="INFO:0001:item:NAME:-1",
            analyzer="technical",
            rule_id="bad",
            severity=Severity.ERROR,
            category=IssueCategory.TECHNICAL,
            message="bad",
            confidence=1.1,
        )
