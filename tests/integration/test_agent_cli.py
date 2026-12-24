from __future__ import annotations

import hashlib
import json
from pathlib import Path

from typer.testing import CliRunner

from mod_translation_qa.cli import app
from mod_translation_qa.parsers.eet_parser import EetParser


def _write_xml(path: Path, translation: str = "Привет") -> None:
    path.write_text(
        f'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>agent_test</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Hello %Name%</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
''',
        encoding="utf-8",
        newline="",
    )


def _summary(source: Path):
    return CliRunner().invoke(
        app,
        [
            "agent",
            "summary",
            str(source),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--no-language-tool",
        ],
    )


def test_agent_summary_returns_stable_file_bound_issue_id(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source)

    first = _summary(source)
    second = _summary(source)

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    first_payload = json.loads(first.stdout)
    second_payload = json.loads(second.stdout)
    issue = first_payload["issues"][0]
    assert issue["id"] == second_payload["issues"][0]["id"]
    assert issue["file_path"] == str(source.resolve())
    assert issue["rule_id"] == "placeholder_mismatch"


def test_agent_summary_distinguishes_identical_xml_files_in_a_project(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    first = project / "first.xml"
    second = project / "second.xml"
    _write_xml(first)
    _write_xml(second)

    result = CliRunner().invoke(
        app,
        [
            "agent",
            "summary",
            str(project),
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--no-language-tool",
        ],
    )

    assert result.exit_code == 0, result.output
    issues = json.loads(result.stdout)["issues"]
    assert {issue["file_path"] for issue in issues} == {str(first.resolve()), str(second.resolve())}
    assert len({issue["id"] for issue in issues}) == 2


def test_agent_issue_with_context_returns_only_selected_record(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source)
    summary = _summary(source)
    issue_id = json.loads(summary.stdout)["issues"][0]["id"]

    result = CliRunner().invoke(
        app,
        [
            "agent",
            "issue",
            str(source),
            "--issue-id",
            issue_id,
            "--with-context",
            "--profile",
            "morrowind",
            "--analyzers",
            "technical",
            "--no-language-tool",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["kind"] == "qa_agent_issue"
    assert payload["record"]["ordinal"] == 0
    assert payload["record"]["original"] == "Hello %Name%"
    assert payload["record"]["translation"] == "Привет"
    assert payload["issue"]["rule_id"] == "placeholder_mismatch"
    assert "patch_template" not in payload


def test_agent_apply_patch_validates_then_applies_and_rechecks(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source)
    document = EetParser().open(source)
    record = next(document.iter_records())
    patch_path = tmp_path / "patch.json"
    patch_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "file_path": str(source.resolve()),
                "file_sha256": document.raw_sha256,
                "changes": [
                    {
                        "record_ordinal": record.ordinal,
                        "record_id": record.record_id,
                        "translation_sha256": hashlib.sha256(record.translation.encode("utf-8")).hexdigest(),
                        "edits": [
                            {
                                "start": len(record.translation),
                                "end": len(record.translation),
                                "before": "",
                                "after": " %Name%",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    before_bytes = source.read_bytes()

    result = CliRunner().invoke(
        app,
        [
            "agent",
            "apply-patch",
            str(source),
            "--patch",
            str(patch_path),
            "--profile",
            "morrowind",
            "--recheck",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "applied"
    assert payload["post_check_issues"] == 0
    assert source.read_bytes() != before_bytes
    assert "<TRADUIT>Привет %Name%</TRADUIT>" in source.read_text(encoding="utf-8")
    assert Path(payload["backup_path"]).read_bytes() == before_bytes
    assert Path(payload["journal_path"]).is_file()


def test_agent_apply_patch_rejects_stale_hash_without_writing(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source)
    document = EetParser().open(source)
    record = next(document.iter_records())
    patch_path = tmp_path / "stale.json"
    patch_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "file_path": str(source.resolve()),
                "file_sha256": "0" * 64,
                "changes": [
                    {
                        "record_ordinal": record.ordinal,
                        "record_id": record.record_id,
                        "translation_sha256": hashlib.sha256(record.translation.encode("utf-8")).hexdigest(),
                        "edits": [
                            {
                                "start": len(record.translation),
                                "end": len(record.translation),
                                "before": "",
                                "after": " %Name%",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    before_bytes = source.read_bytes()

    result = CliRunner().invoke(
        app,
        [
            "agent",
            "apply-patch",
            str(source),
            "--patch",
            str(patch_path),
            "--profile",
            "morrowind",
            "--recheck",
        ],
    )

    assert result.exit_code == 2
    assert json.loads(result.stderr)["status"] == "rejected"
    assert source.read_bytes() == before_bytes


def test_agent_apply_patch_rejects_edit_inside_existing_placeholder(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source, "Привет %Name%")
    document = EetParser().open(source)
    record = next(document.iter_records())
    start = record.translation.index("%Name%")
    patch_path = tmp_path / "unsafe.json"
    patch_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "file_path": str(source.resolve()),
                "file_sha256": document.raw_sha256,
                "changes": [
                    {
                        "record_ordinal": record.ordinal,
                        "record_id": record.record_id,
                        "translation_sha256": hashlib.sha256(record.translation.encode("utf-8")).hexdigest(),
                        "edits": [
                            {
                                "start": start,
                                "end": start + len("%Name%"),
                                "before": "%Name%",
                                "after": "%Player%",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    before_bytes = source.read_bytes()

    result = CliRunner().invoke(
        app,
        [
            "agent",
            "apply-patch",
            str(source),
            "--patch",
            str(patch_path),
            "--profile",
            "morrowind",
            "--recheck",
        ],
    )

    assert result.exit_code == 2
    assert "overlaps a tag or placeholder" in json.loads(result.stderr)["message"]
    assert source.read_bytes() == before_bytes


def test_agent_apply_patch_requires_recheck(tmp_path: Path) -> None:
    source = tmp_path / "agent.xml"
    _write_xml(source)
    patch_path = tmp_path / "unused.json"
    patch_path.write_text("{}", encoding="utf-8")

    result = CliRunner().invoke(
        app,
        ["agent", "apply-patch", str(source), "--patch", str(patch_path)],
    )

    assert result.exit_code == 2
    assert "--recheck is required" in result.stderr
