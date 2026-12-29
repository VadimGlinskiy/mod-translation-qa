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


def test_html_report_stage14_compare_highlight_coverage_and_xss_safety() -> None:
    issue = Issue(
        record_id="INFO:0002:dlg:NAM1:0",
        analyzer="technical",
        rule_id="placeholder_mismatch",
        severity=Severity.ERROR,
        category=IssueCategory.TECHNICAL,
        message="Не совпадают подстановочные метки",
        original_text="Welcome back, %PCName! <script>alert(1)</script>",
        translated_text="С возвращением! <img src=x onerror=alert(1)>",
        original_fragment="%PCName",
        suggestion="С возвращением, %PCName!",
        context={"missing": ["%PCName"], "previous": "Hi there"},
    )
    result = QaRunResult(
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0.0",
        file_path="mini_mod.xml",
        file_sha256="a" * 64,
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=0.3,
        document=DocumentInfoModel(
            path="mini_mod.xml",
            size_bytes=512,
            encoding="cp1251",
            bom=False,
            newline="\n",
            record_count=10,
            root_tag="DocumentElement",
        ),
        status=QaStatus.ISSUES_FOUND,
        score=82.0,
        issues=[issue],
        analyzer_status={"technical": "ok", "grammar": "disabled"},
        coverage={"complete_check": False, "limitations": ["languagetool_disabled"]},
    )

    html = render_html(result)

    # HTML-02: side-by-side original & translation with missing marker highlighted
    assert "Оригинал" in html and "Перевод" in html
    assert '<mark class="hl-ins">%PCName</mark>' in html
    assert "Должно быть (как в оригинале):" in html and "%PCName" in html
    assert "С возвращением, %PCName!" in html
    assert "Соседний контекст" in html

    # HTML-03: incomplete coverage banner and disabled analyzer shown honestly
    assert 'data-incomplete="true"' in html
    assert "languagetool_disabled" in html
    assert "Грамматика: отключён" in html

    # HTML-04 & HTML-05: search, grouping, stats panel, single-game filter hidden
    assert 'id="search-input"' in html
    assert 'id="group-mode"' in html
    assert 'id="game-filter" aria-label="Игра" hidden' in html
    assert "Статистика качества" in html

    # HTML-06 & HTML-07: theme toggle, export decisions, offline & XSS safety
    assert 'id="theme-toggle"' in html
    assert 'id="export-decisions"' in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x onerror=alert(1)>" not in html
    assert "http://" not in html and "https://" not in html


def test_html_report_long_text_excerpt_and_full_toggle() -> None:
    long_orig = "Start " + ("word " * 120) + "target_end"
    long_trad = "Начало " + ("слово " * 120) + "ошыбка тут"
    pos = long_trad.find("ошыбка")
    issue = Issue(
        record_id="BOOK:0001:bk:DESC:0",
        analyzer="spelling",
        rule_id="lt_spelling",
        severity=Severity.WARNING,
        category=IssueCategory.SPELLING,
        message="Орфография",
        original_text=long_orig,
        translated_text=long_trad,
        original_fragment="ошыбка",
        fragment_start=pos,
        fragment_end=pos + len("ошыбка"),
    )
    result = QaRunResult(
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0.0",
        file_path="book.xml",
        file_sha256="b" * 64,
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=0.1,
        document=DocumentInfoModel(
            path="book.xml",
            size_bytes=2000,
            encoding="cp1251",
            bom=False,
            newline="\n",
            record_count=1,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED_WITH_WARNINGS,
        score=95.0,
        issues=[issue],
    )
    html = render_html(result)
    assert "Показать полный текст записи" in html
    assert '<mark class="hl">ошыбка</mark>' in html
