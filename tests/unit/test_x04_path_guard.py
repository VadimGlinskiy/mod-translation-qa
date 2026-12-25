from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mod_translation_qa.autofix.patch_export import export_patch
from mod_translation_qa.cli import app
from mod_translation_qa.core.exceptions import EetWriteError, QaError
from mod_translation_qa.core.path_guard import guard_output_path

runner = CliRunner()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_xml(path: Path) -> Path:
    path.write_text(
        '<?xml version="1.0" standalone="yes"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>E1</EDID><INDEX>0</INDEX>'
        '<ORIGINAL>Hello.</ORIGINAL><TRADUIT>Привет.</TRADUIT><STATUS>50</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8-sig",
    )
    return path


def test_x04_rejects_same_path_relative_dots_case_and_hardlink(tmp_path: Path) -> None:
    xml = _write_xml(tmp_path / "MyMod.xml")
    before_sha = _sha(xml)

    # 1) Exact same path
    with pytest.raises(QaError, match="Path collision"):
        guard_output_path(xml, [xml], label="report")

    # 2) Relative path with ..
    sub = tmp_path / "nested"
    sub.mkdir()
    rel_dots = sub / ".." / "MyMod.xml"
    with pytest.raises(QaError, match="Path collision"):
        guard_output_path(rel_dots, [xml], label="report")

    # 3) Windows case-insensitive variant
    if os.name == "nt":
        upper = tmp_path / "MYMOD.XML"
        with pytest.raises(QaError, match="Path collision"):
            guard_output_path(upper, [xml], label="report")

    # 4) Hardlink to same file
    link = tmp_path / "alias_link.xml"
    os.link(xml, link)
    with pytest.raises(QaError, match="Path collision"):
        guard_output_path(link, [xml], label="report")

    # 5) CLI check refuses before touching source XML
    res = runner.invoke(app, ["check", str(xml), "-p", "oblivion", "--analyzers", "technical", "-r", "json", "-o", str(rel_dots)])
    assert res.exit_code == 1
    assert _sha(xml) == before_sha


def test_x04_blocks_writing_reports_db_or_patch_inside_translator_work(tmp_path: Path) -> None:
    work = tmp_path / "work" / "ModA"
    (work / "out").mkdir(parents=True)
    (work / "state").mkdir(parents=True)
    backup = _write_xml(work / "orig_backup.xml")
    (work / "manifest.json").write_text('{"mod_xml":"ModA.xml"}', encoding="utf-8")
    before_backup_sha = _sha(backup)

    # Refuses report/db inside translator work/out or work/state
    with pytest.raises(QaError, match="Protected translator path"):
        guard_output_path(work / "out" / "qa_report.json", [work], label="report")
    with pytest.raises(QaError, match="Protected translator path"):
        guard_output_path(work / "state" / "qa.sqlite", [work], label="db")
    with pytest.raises(QaError, match="Protected translator path"):
        guard_output_path(work / "manifest.json", [work], label="report")

    # export_patch also blocks writing into real translator work/out/qa_fixes.json
    with pytest.raises(EetWriteError, match="Protected translator path"):
        export_patch([], work / "out" / "qa_fixes.json")

    # External path outside work/ is allowed
    guard_output_path(tmp_path / "external" / "qa_fixes.json", [work], label="export")
    assert _sha(backup) == before_backup_sha
