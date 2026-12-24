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
