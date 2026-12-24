from __future__ import annotations

import json

from mod_translation_qa.core.models import (
    DocumentInfoModel,
    Issue,
    IssueCategory,
    QaRunResult,
    QaStatus,
    Severity,
)
from mod_translation_qa.reports.json_report import render_json


def test_json_report_keeps_all_issues_and_skipped_analyzers() -> None:
    issues = [
        Issue(
            record_id=f"INFO:{index:04}:item:NAME:-1",
            analyzer="technical",
            rule_id="empty_translation",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message=f"Проблема {index}",
        )
        for index in range(37)
    ]
    result = QaRunResult(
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
            record_count=37,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED_WITH_WARNINGS,
        score=0.0,
        issues=issues,
        skipped_analyzers=["grammar", "semantic"],
    )

    payload = json.loads(render_json(result))

    assert payload["schema_version"] == "1.0"
    assert len(payload["issues"]) == 37
    assert payload["issues"][-1]["record_id"] == issues[-1].record_id
    assert payload["skipped_analyzers"] == ["grammar", "semantic"]
