from __future__ import annotations

import pytest

from mod_translation_qa.core.exceptions import EetParseError
from mod_translation_qa.parsers.eet_parser import EetParser


_RECORD = """  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>hello</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Привет, мир</ORIGINAL>
    <TRADUIT>Здравствуйте &amp; добро пожаловать</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>"""


def _document_text() -> str:
    return f'<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n{_RECORD}\n</DocumentElement>\n'


@pytest.mark.parametrize(
    ("line_style", "bom", "expected_style", "expected_newline"),
    [
        ("LF", False, "LF", "\n"),
        ("LF", True, "LF", "\n"),
        ("CRLF", False, "CRLF", "\r\n"),
        ("CRLF", True, "CRLF", "\r\n"),
        ("mixed", False, "mixed", "\r\n"),
    ],
)
def test_open_reads_utf8_bom_and_line_endings(
    tmp_path,
    line_style: str,
    bom: bool,
    expected_style: str,
    expected_newline: str,
) -> None:
    text = _document_text()
    if line_style == "CRLF":
        text = text.replace("\n", "\r\n")
    elif line_style == "mixed":
        text = text.replace("\n", "\r\n", 1)
    raw = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
    path = tmp_path / "translated.xml"
    path.write_bytes(raw)

    document = EetParser().open(path)
    record = next(document.iter_records())

    assert document.encoding == "utf-8"
    assert document.bom is bom
    assert document.newline_style == expected_style
    assert document.newline == expected_newline
    assert record.original == "Привет, мир"
    assert record.translation == "Здравствуйте & добро пожаловать"


def test_open_rejects_invalid_utf8_with_source_location(tmp_path) -> None:
    raw = _document_text().encode("utf-8").replace("Привет".encode("utf-8"), b"\xff")
    path = tmp_path / "invalid-utf8.xml"
    path.write_bytes(raw)

    with pytest.raises(EetParseError, match="Cannot decode") as caught:
        EetParser().open(path)

    assert caught.value.offset == raw.index(b"\xff")
    assert caught.value.line == 8
