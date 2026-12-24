from __future__ import annotations

from mod_translation_qa.core.models import (
    DocumentInfoModel,
    Issue,
    IssueCategory,
    QaRunResult,
    QaStatus,
    Severity,
)
from mod_translation_qa.reports.html_report import render_html
from mod_translation_qa.reports.file_groups import chunk_label


def test_chunk_pattern_groups_versioned_xml_names_without_removing_file_id() -> None:
    filename = "girls-7441178D.xml"

    assert chunk_label(filename, ["girls-*.xml"]) == "girls"
    assert chunk_label("other-7441178D.xml", ["girls-*.xml"]) == "other-7441178D"


def test_html_report_filters_by_game_category_severity_and_chunk() -> None:
    issue = Issue(
        record_id="INFO:0001:item:NAME:-1",
        analyzer="technical",
        rule_id="empty_translation",
        severity=Severity.WARNING,
        category=IssueCategory.TECHNICAL,
        message="Пустой перевод",
        chunk="quests_01",
    )
    result = QaRunResult(
        engine_version="0.1.0",
        profile_id="morrowind",
        profile_version="1.0.0",
        file_path="quests_01.xml",
        file_sha256="0" * 64,
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=1.0,
        document=DocumentInfoModel(
            path="quests_01.xml",
            size_bytes=1,
            encoding="utf-8",
            bom=False,
            newline="\n",
            record_count=1,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED_WITH_WARNINGS,
        score=97.0,
        issues=[issue],
    )

    html = render_html(result)

    for filter_id in ("game-filter", "category-filter", "severity-filter", "chunk-filter"):
        assert f'id="{filter_id}"' in html
    assert 'data-game="morrowind"' in html
    assert 'data-category="technical"' in html
    assert 'data-severity="warning"' in html
    assert 'data-chunk="quests_01"' in html
    assert 'option value="quests_01"' in html
    assert 'category.addEventListener("change", update)' in html
    assert 'chunk.addEventListener("change", update)' in html
    assert "https://" not in html
