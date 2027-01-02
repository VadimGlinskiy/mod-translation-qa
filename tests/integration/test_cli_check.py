from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from mod_translation_qa.cli import app


def test_check_runs_one_xml_without_work_or_context_files(tmp_path, monkeypatch) -> None:
    source = tmp_path / "single.xml"
    report = tmp_path / "report.json"
    xml = """<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>single</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Ready.</ORIGINAL>
    <TRADUIT>Ready.</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    source.write_text(xml, encoding="utf-8", newline="")
    before = source.read_bytes()
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        app,
        [
            "check",
            str(source),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--no-language-tool",
            "--report",
            "json",
            "--output",
            str(report),
            "--quiet",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["profile_id"] == "morrowind"
    assert payload["summary"]["records_checked"] == 1
    assert payload["context_files"] == []
    assert source.read_bytes() == before
    assert {item.name for item in tmp_path.iterdir()} == {"single.xml", "report.json"}


def test_check_applies_profile_analyzer_status_and_limit_options(tmp_path) -> None:
    source = tmp_path / "filtered.xml"
    report = tmp_path / "filtered.json"
    records = []
    for form_id, status, translation in (
        ("0001", "10", "Wait !"),
        ("0002", "50", "Готово."),
        ("0003", "60", "Завершено."),
    ):
        records.append(
            f"""  <ESP>
    <GRUP>INFO</GRUP>
    <ID>{form_id}</ID>
    <EDID>item_{form_id}</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Ready.</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>{status}</STATUS>
  </ESP>"""
        )
    xml = '<?xml version="1.0" encoding="utf-8"?>\
<DocumentElement>\
' + "\
".join(records) + "\
</DocumentElement>\
"
    source.write_text(xml, encoding="utf-8", newline="")

    result = CliRunner().invoke(
        app,
        [
            "check",
            str(source),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--all-records",
            "--status",
            "50",
            "--status",
            "60",
            "--limit",
            "2",
            "--report",
            "json",
            "--output",
            str(report),
            "--no-language-tool",
            "--quiet",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["profile_id"] == "morrowind"
    assert payload["options"]["analyzers"] == ["technical", "profanity"]
    assert payload["options"]["only_translated"] is False
    assert payload["options"]["statuses"] == ["50", "60"]
    assert payload["options"]["limit"] == 2
    assert payload["summary"]["records_checked"] == 2
    assert payload["issues"] == []


def test_check_writes_each_report_format(tmp_path) -> None:
    import pytest

    source = tmp_path / "formats.xml"
    xml = """<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>format</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Ready.</ORIGINAL>
    <TRADUIT>Ready.</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    source.write_text(xml, encoding="utf-8", newline="")

    for report_format in ("console", "json", "html"):
        report = tmp_path / f"report.{report_format}"
        result = CliRunner().invoke(
            app,
            [
                "check",
                str(source),
                "--profile",
                "morrowind",
                "--analyzers",
                "technical",
                "--report",
                report_format,
                "--output",
                str(report),
                "--no-language-tool",
                "--quiet",
            ],
        )
        assert result.exit_code == 0, result.output
        contents = report.read_text(encoding="utf-8")
        assert contents
        if report_format == "json":
            assert json.loads(contents)["profile_id"] == "morrowind"
        elif report_format == "html":
            assert contents.startswith("<!doctype html>")
        else:
            assert "Morrowind" in contents or "morrowind" in contents.lower()


def test_context_file_metadata_is_present_in_all_report_formats(tmp_path) -> None:
    project = tmp_path / "work" / "Mod"
    project.mkdir(parents=True)
    source = project / "translated.xml"
    _write_single_record(source, "Ready.", "Готово.")
    glossary = project / "GLOSSARY.md"
    glossary.write_text("# Mod Master Glossary\n\n- Door -> Дверь\n", encoding="utf-8")

    outputs = {}
    for report_format in ("console", "json", "html"):
        report = tmp_path / f"context.{report_format}"
        result = CliRunner().invoke(
            app,
            [
                "check",
                str(source),
                "--profile",
                "morrowind",
                "--analyzers",
                "technical",
                "--report",
                report_format,
                "--output",
                str(report),
                "--no-language-tool",
                "--quiet",
            ],
        )
        assert result.exit_code == 0, result.output
        outputs[report_format] = report.read_text(encoding="utf-8")

    payload = json.loads(outputs["json"])
    item = next(file for file in payload["context_files"] if file["file_name"] == "GLOSSARY.md")
    assert item["kind"] == "master_glossary"
    assert item["size_bytes"] == glossary.stat().st_size
    assert item["modified_at"]
    assert len(item["sha256"]) == 64
    assert item["path"] == str(glossary.resolve())
    assert "Контекстные файлы: 1" in outputs["console"]
    assert item["sha256"] in outputs["console"]
    assert "Использованные контекстные файлы: 1" in outputs["html"]
    assert item["sha256"] in outputs["html"]


def test_repeat_check_reuses_only_unchanged_record_cache(tmp_path) -> None:
    from mod_translation_qa.config import QaConfig
    from mod_translation_qa.core.engine import QAEngine

    source = tmp_path / "two_records.xml"
    first = """  <ESP>
    <GRUP>INFO</GRUP><ID>0001</ID><EDID>one</EDID><CHAMP>NAME</CHAMP>
    <ORIGINAL>First line.</ORIGINAL><TRADUIT>Первая строка.</TRADUIT><INDEX>-1</INDEX><STATUS>50</STATUS>
  </ESP>"""
    second = """  <ESP>
    <GRUP>INFO</GRUP><ID>0002</ID><EDID>two</EDID><CHAMP>NAME</CHAMP>
    <ORIGINAL>Second line.</ORIGINAL><TRADUIT>Вторая строка.</TRADUIT><INDEX>-1</INDEX><STATUS>50</STATUS>
  </ESP>"""
    source.write_text(f'<DocumentElement>\n{first}\n{second}\n</DocumentElement>\n', encoding="utf-8")
    config = QaConfig(language_tool=False, db_path=tmp_path / "qa.sqlite", progress_every=0)
    engine = QAEngine("morrowind", config)

    initial = engine.check_file(source, analyzers={"technical"}, progress=False)
    repeated = engine.check_file(source, analyzers={"technical"}, progress=False)
    source.write_text(
        f'<DocumentElement>\n{first}\n{second.replace("Вторая строка.", "Обновлённая строка.")}\n</DocumentElement>\n',
        encoding="utf-8",
    )
    changed = engine.check_file(source, analyzers={"technical"}, progress=False)

    assert (initial.cache_hits, initial.cache_misses) == (0, 2)
    assert (repeated.cache_hits, repeated.cache_misses) == (2, 0)
    assert (changed.cache_hits, changed.cache_misses) == (1, 1)
    assert repeated.summary.total == initial.summary.total


def test_chunk_pattern_groups_versioned_xml_but_keeps_exact_file_identity(tmp_path) -> None:
    source = tmp_path / "girls-7441178D.xml"
    report = tmp_path / "girls.json"
    _write_single_record(source, "Ready.", "Ready.")

    result = CliRunner().invoke(
        app,
        [
            "check",
            str(source),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--chunk-pattern",
            "girls-*.xml",
            "--report",
            "json",
            "--output",
            str(report),
            "--no-language-tool",
            "--quiet",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text(encoding="utf-8"))
    issue = payload["issues"][0]
    assert issue["chunk"] == "girls"
    assert issue["file_path"] == str(source.resolve())
    assert payload["options"]["chunk_patterns"] == ["girls-*.xml"]


def test_check_directory_reports_multiple_versioned_xmls_as_one_chunk_group(tmp_path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    for filename in ("girls-7441178D.xml", "girls-991144AA.xml", "boys-ABCDEF01.xml"):
        _write_single_record(project / filename, "Ready.", "Ready.")
    report = tmp_path / "project-report.json"

    result = CliRunner().invoke(
        app,
        [
            "check",
            str(project),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--chunk-pattern",
            "girls-*.xml",
            "--report",
            "json",
            "--output",
            str(report),
            "--no-language-tool",
            "--quiet",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert len(payload["files"]) == 3
    assert {issue["chunk"] for issue in payload["issues"]} == {
        "girls",
        "boys-ABCDEF01",
    }
    assert {Path(path).name for path in payload["files"]} == {
        "girls-7441178D.xml",
        "girls-991144AA.xml",
        "boys-ABCDEF01.xml",
    }


def _write_single_record(path: Path, original: str, translation: str) -> None:
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>exit_code</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>{original}</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
""",
        encoding="utf-8",
        newline="",
    )


def test_check_returns_zero_for_clean_result(tmp_path) -> None:
    source = tmp_path / "clean.xml"
    _write_single_record(source, "Ready.", "Ready.")

    result = CliRunner().invoke(
        app,
        ["check", str(source), "--analyzers", "technical", "--no-language-tool", "--quiet"],
    )

    assert result.exit_code == 0, result.output


def test_check_returns_two_for_blocking_issue(tmp_path) -> None:
    source = tmp_path / "blocking.xml"
    _write_single_record(source, "Use %s now.", "Use it now.")

    result = CliRunner().invoke(
        app,
        ["check", str(source), "--analyzers", "technical", "--no-language-tool", "--quiet"],
    )

    assert "placeholder_mismatch" in result.output
    assert result.exit_code == 2


def test_check_with_blocking_issue_does_not_write_xml_or_change_eet_status(tmp_path) -> None:
    source = tmp_path / "blocking-read-only.xml"
    _write_single_record(source, "Use %s now.", "Use it now.")
    before = source.read_bytes()

    result = CliRunner().invoke(
        app,
        ["check", str(source), "--analyzers", "technical", "--no-language-tool", "--quiet"],
    )

    assert result.exit_code == 2
    assert "placeholder_mismatch" in result.output
    assert source.read_bytes() == before


def test_check_returns_one_for_xml_parse_error(tmp_path) -> None:
    source = tmp_path / "broken.xml"
    source.write_text("<DocumentElement><ESP>", encoding="utf-8")

    result = CliRunner().invoke(
        app,
        ["check", str(source), "--analyzers", "technical", "--no-language-tool", "--quiet"],
    )

    assert result.exit_code == 1
    assert "ERROR:" in result.output


def test_check_returns_zero_for_nonblocking_warning(tmp_path) -> None:
    source = tmp_path / "warning.xml"
    _write_single_record(source, "Wait!", "Wait !")

    result = CliRunner().invoke(
        app,
        ["check", str(source), "--analyzers", "technical", "--no-language-tool", "--quiet"],
    )

    assert "[warning]" in result.output
    assert result.exit_code == 0
