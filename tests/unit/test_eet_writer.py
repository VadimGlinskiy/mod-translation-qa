from __future__ import annotations

from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def _edit(record, after_text: str) -> TextEdit:
    return TextEdit(
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        fragment_start=0,
        fragment_end=len(record.translation),
        before_fragment=record.translation,
        after_fragment=after_text,
        before_text=record.translation,
        after_text=after_text,
        rule_id="test_replace_translation",
        level="safe",
    )


def test_writer_changes_only_translation_bytes_and_preserves_document_format(tmp_path) -> None:
    text = '''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <!-- keep this comment -->
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>hello</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Old text</ORIGINAL>
    <TRADUIT>Старый перевод</TRADUIT>
    <EXTRA>Keep &amp; exact</EXTRA>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
  <!-- keep this trailer -->
</DocumentElement>
'''
    original_bytes = b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8")
    path = tmp_path / "writer.xml"
    path.write_bytes(original_bytes)
    record = next(EetParser().open(path).iter_records())

    result = EetWriter().apply(path, [_edit(record, "Новый перевод")])

    expected_bytes = original_bytes.replace(
        "<TRADUIT>Старый перевод</TRADUIT>".encode("utf-8"),
        "<TRADUIT>Новый перевод</TRADUIT>".encode("utf-8"),
        1,
    )
    assert result.updated == 1
    assert path.read_bytes() == expected_bytes
    assert next(EetParser().open(path).iter_records()).translation == "Новый перевод"
