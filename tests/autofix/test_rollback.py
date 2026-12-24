from __future__ import annotations

import json

import pytest

from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.core.exceptions import EetWriteError
from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def _xml(translation: str) -> bytes:
    text = f'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>hello</EDID>
<CHAMP>NAME</CHAMP><ORIGINAL>Hello!</ORIGINAL><TRADUIT>{translation}</TRADUIT>
<INDEX>-1</INDEX><STATUS>50</STATUS></ESP></DocumentElement>
'''
    return text.encode("utf-8")


def _apply_fix(path, *, journal_dir, backup_dir) -> bytes:
    original_bytes = path.read_bytes()
    record = next(EetParser().open(path).iter_records())
    edit = TextEdit(
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        fragment_start=5,
        fragment_end=7,
        before_fragment=" !",
        after_fragment="!",
        before_text=record.translation,
        after_text="Hello!",
        rule_id="space_before_punctuation",
        level="safe",
    )
    EetWriter().apply(
        path,
        [edit],
        expected_file_sha256=sha256_bytes(original_bytes),
        backup_dir=backup_dir,
        journal_dir=journal_dir,
        run_id="manual-run",
        metadata={"mode": "safe", "profile": "morrowind"},
    )
    return original_bytes


def test_manual_rollback_restores_backup_and_journals_result(tmp_path) -> None:
    path = tmp_path / "translation.xml"
    original_bytes = _xml("Hello !")
    path.write_bytes(original_bytes)
    journal_dir = tmp_path / "journal"
    backup_dir = tmp_path / "backups"
    _apply_fix(path, journal_dir=journal_dir, backup_dir=backup_dir)

    result = rollback_run("manual-run", journal_dir)

    assert result["restored"] is True
    assert path.read_bytes() == original_bytes
    journal = [json.loads(line) for line in (journal_dir / "manual-run.jsonl").read_text(encoding="utf-8").splitlines()]
    assert journal[-1]["type"] == "rollback"
    assert journal[-1]["result"] == "rolled_back"


def test_manual_rollback_refuses_to_overwrite_later_file_changes(tmp_path) -> None:
    path = tmp_path / "translation.xml"
    path.write_bytes(_xml("Hello !"))
    journal_dir = tmp_path / "journal"
    _apply_fix(path, journal_dir=journal_dir, backup_dir=tmp_path / "backups")
    later_bytes = _xml("Изменил переводчик после AutoFix")
    path.write_bytes(later_bytes)

    with pytest.raises(EetWriteError, match="File changed after the fix run"):
        rollback_run("manual-run", journal_dir)

    assert path.read_bytes() == later_bytes
