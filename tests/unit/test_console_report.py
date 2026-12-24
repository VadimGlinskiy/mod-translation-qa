from __future__ import annotations

from mod_translation_qa import cli
from mod_translation_qa.core.models import DocumentInfoModel, QaRunResult, QaStatus
from mod_translation_qa.reports.console_report import render_console


def test_console_report_is_compact_russian_utf8_text() -> None:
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
            record_count=1,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED,
        score=100.0,
    )

    rendered = render_console(result)

    assert "Результат: ошибок нет" in rendered
    assert "Записи: 0 проверено из 1" in rendered
    assert "Контекстные файлы: 0" in rendered
    assert "critical" not in rendered
    assert rendered.encode("utf-8").decode("utf-8") == rendered
    assert len(rendered.splitlines()) <= 7


def test_cli_configures_utf8_for_windows_standard_streams(monkeypatch) -> None:
    class ReconfigurableStream:
        def __init__(self) -> None:
            self.options = None

        def reconfigure(self, **options) -> None:
            self.options = options

    stdout = ReconfigurableStream()
    stderr = ReconfigurableStream()
    monkeypatch.setattr(cli.sys, "stdout", stdout)
    monkeypatch.setattr(cli.sys, "stderr", stderr)

    cli._configure_utf8_console()

    assert stdout.options == {"encoding": "utf-8", "errors": "backslashreplace"}
    assert stderr.options == {"encoding": "utf-8", "errors": "backslashreplace"}
