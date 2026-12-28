from __future__ import annotations

from pathlib import Path

from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def test_autofix_and_rollback_preserve_invalid_control_reference(tmp_path: Path) -> None:
    xml_path = tmp_path / "control_ref.xml"
    raw = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<DocumentElement><ESP><GRUP>MISC</GRUP><ID>00001234</ID><EDID>TestItem</EDID>"
        "<CHAMP>FULL</CHAMP><INDEX>1</INDEX><STATUS>1</STATUS>"
        "<ORIGINAL>Note &#x2; text!</ORIGINAL>"
        "<TRADUIT>Заметка &#x2; текст !</TRADUIT>"
        "</ESP></DocumentElement>\n"
    )
    xml_path.write_bytes(raw.encode("utf-8"))
    original_bytes = xml_path.read_bytes()
    original_sha = sha256_bytes(original_bytes)

    record = next(EetParser().open(xml_path).iter_records())
    assert "[[EETREF_" in record.translation

    pos = record.translation.index(" !")
    edit = TextEdit(
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        fragment_start=pos,
        fragment_end=pos + 2,
        before_fragment=" !",
        after_fragment="!",
        before_text=record.translation,
        after_text=record.translation[:pos] + "!" + record.translation[pos + 2 :],
        rule_id="space_before_punctuation",
        level="safe",
    )

    journal_dir = tmp_path / "journal"
    backup_dir = tmp_path / "backups"
    EetWriter().apply(
        xml_path,
        [edit],
        expected_file_sha256=original_sha,
        backup_dir=backup_dir,
        journal_dir=journal_dir,
        run_id="ctrl-ref-run",
        metadata={"mode": "safe", "profile": "fallout4"},
    )

    updated_bytes = xml_path.read_bytes()
    assert b"&#x2;" in updated_bytes
    assert b" !" not in updated_bytes
    assert updated_bytes != original_bytes

    rb = rollback_run("ctrl-ref-run", journal_dir)
    assert rb["restored"] is True
    assert sha256_bytes(xml_path.read_bytes()) == original_sha
