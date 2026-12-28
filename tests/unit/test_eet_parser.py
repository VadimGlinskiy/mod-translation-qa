from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.core.exceptions import EetParseError, UnsafeXmlError
from mod_translation_qa.parsers import eet_parser as eet_parser_module
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.xml_parser import parse_xml_block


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


def test_open_preserves_invalid_numeric_character_reference_as_eet_token(tmp_path) -> None:
    text = _document_text().replace(
        "<ORIGINAL>Привет, мир</ORIGINAL>",
        "<ORIGINAL>Control &#x2; reference</ORIGINAL>",
    ).replace(
        "<TRADUIT>Здравствуйте &amp; добро пожаловать</TRADUIT>",
        "<TRADUIT>Оставить &#x2; как есть</TRADUIT>",
    )
    path = tmp_path / "control-reference.xml"
    path.write_text(text, encoding="utf-8")

    document = EetParser().open(path)
    record = next(document.iter_records())

    assert record.original == "Control [[EETREF_262378323b]] reference"
    assert record.translation == "Оставить [[EETREF_262378323b]] как есть"
    assert "&#x2;" in document.text
    assert path.read_text(encoding="utf-8") == text


def test_parse_block_preserves_invalid_references_in_attributes_and_skips_cdata_comments() -> None:
    element = parse_xml_block(
        '<ESP note="&#x2;">before &#x2;<!-- &#x2; --><![CDATA[ &#x2; ]]></ESP>'
    )

    assert element.attrib["note"] == "[[EETREF_262378323b]]"
    assert element.text == "before [[EETREF_262378323b]] &#x2; "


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


def test_open_rejects_oversized_file_before_reading_it(tmp_path, monkeypatch) -> None:
    path = tmp_path / "too-large.xml"
    path.write_bytes(_document_text().encode("utf-8"))

    def fail_if_read_bytes_is_called(_path: Path) -> bytes:
        raise AssertionError("oversized file was read before its size was checked")

    monkeypatch.setattr(Path, "read_bytes", fail_if_read_bytes_is_called)

    with pytest.raises(EetParseError, match="File is too large"):
        EetParser(max_file_bytes=16).open(path)


def test_open_requests_only_the_file_size_instead_of_the_configured_maximum(tmp_path, monkeypatch) -> None:
    path = tmp_path / "small.xml"
    path.write_text(_document_text(), encoding="utf-8")
    original_open = Path.open
    requested_sizes: list[int] = []

    class ReadSpy:
        def __init__(self, stream) -> None:
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def read(self, size: int = -1) -> bytes:
            requested_sizes.append(size)
            return self.stream.read(size)

    def tracked_open(target: Path, *args, **kwargs):
        return ReadSpy(original_open(target, *args, **kwargs))

    monkeypatch.setattr(Path, "open", tracked_open)

    document = EetParser().open(path)

    assert document.expected_blocks == 1
    assert requested_sizes == [path.stat().st_size + 1]


def test_open_rejects_a_field_over_the_configured_limit(tmp_path) -> None:
    path = tmp_path / "long-field.xml"
    path.write_text(_document_text(), encoding="utf-8")

    with pytest.raises(EetParseError, match=r"Field <ORIGINAL> is too long"):
        list(EetParser(max_field_chars=8).open(path).iter_records())


def test_open_reports_malformed_xml_with_record_location(tmp_path) -> None:
    path = tmp_path / "malformed.xml"
    path.write_text(_document_text().replace("</TRADUIT>", "</TRADUIT", 1), encoding="utf-8")

    with pytest.raises(EetParseError, match="Malformed XML block") as caught:
        list(EetParser().open(path).iter_records())

    assert caught.value.ordinal == 0
    assert caught.value.line is not None


@pytest.mark.parametrize(
    "declaration",
    [
        '<!DOCTYPE DocumentElement SYSTEM "file:///private/secret">',
        '<!DOCTYPE DocumentElement [<!ENTITY secret "expanded">]>',
        '<!ENTITY secret SYSTEM "file:///private/secret">',
    ],
)
def test_open_rejects_dtd_and_entity_declarations(tmp_path, declaration: str) -> None:
    path = tmp_path / "unsafe.xml"
    path.write_text(declaration + "\n" + _document_text(), encoding="utf-8")

    with pytest.raises(UnsafeXmlError, match="DOCTYPE or ENTITY"):
        EetParser().open(path)


def test_open_handles_missing_optional_fields_empty_translation_and_escaped_multiline_text(tmp_path) -> None:
    record_xml = """  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0002</ID>
    <EDID>optional_fields</EDID>
    <CHAMP>TEXT</CHAMP>
    <ORIGINAL>Первая строка
&quot;кавычки&quot; &amp; &lt;поле&gt;</ORIGINAL>
    <TRADUIT />
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
    <EXTRA>Дополнительное &amp; неизвестное поле</EXTRA>
  </ESP>"""
    path = tmp_path / "optional-fields.xml"
    path.write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n{record_xml}\n</DocumentElement>\n',
        encoding="utf-8",
    )

    record = next(EetParser().open(path).iter_records())

    assert record.original == 'Первая строка\n"кавычки" & <поле>'
    assert record.translation == ""
    assert record.trad_self_closing is True
    assert record.translation_span is None
    assert record.perso == ""
    assert record.idstexte == ""
    assert record.comment == ""
    assert record.icon == ""
    assert record.fields["EXTRA"] == "Дополнительное & неизвестное поле"


def test_open_rejects_nested_xml_inside_record_field(tmp_path) -> None:
    text = _document_text().replace(
        "<ORIGINAL>Привет, мир</ORIGINAL>",
        "<ORIGINAL><EM>Привет</EM></ORIGINAL>",
    )
    path = tmp_path / "nested-field.xml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(EetParseError, match=r"Field <ORIGINAL> contains nested XML elements"):
        list(EetParser().open(path).iter_records())


def test_record_uid_uses_identity_fields_and_occurrence_without_collisions(tmp_path) -> None:
    duplicate = _RECORD.replace("<EDID>hello</EDID>", "<EDID>duplicate</EDID>")
    duplicate_second = duplicate.replace(
        "Здравствуйте &amp; добро пожаловать",
        "Второй перевод",
    )
    colon_in_edid = _RECORD.replace("<EDID>hello</EDID>", "<EDID>foo:bar</EDID>")
    colon_in_champ = (
        _RECORD.replace("<EDID>hello</EDID>", "<EDID>foo</EDID>")
        .replace("<CHAMP>NAME</CHAMP>", "<CHAMP>bar:NAME</CHAMP>")
    )
    text = (
        '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n'
        + "\n".join((duplicate, duplicate_second, colon_in_edid, colon_in_champ))
        + "\n</DocumentElement>\n"
    )
    path = tmp_path / "record-uids.xml"
    path.write_text(text, encoding="utf-8")

    records = list(EetParser().open(path).iter_records())

    assert [record.record_uid for record in records] == [
        "INFO|0001|duplicate|NAME|-1",
        "INFO|0001|duplicate|NAME|-1#2",
        "INFO|0001|foo%3Abar|NAME|-1",
        "INFO|0001|foo|bar%3ANAME|-1",
    ]
    assert records[0].identity.occurrence == 1
    assert records[1].identity.occurrence == 2
    assert records[0].record_id == "INFO:0001:duplicate:NAME:-1"
    assert records[1].record_id == "INFO:0001:duplicate:NAME:-1#2"
    assert records[0].identity.locator()["record_uid"] == records[0].record_uid


def test_record_uid_marks_missing_identity_fields(tmp_path) -> None:
    record_xml = _RECORD.replace("    <EDID>hello</EDID>\n", "")
    path = tmp_path / "partial-record.xml"
    path.write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n{record_xml}\n</DocumentElement>\n',
        encoding="utf-8",
    )

    record = next(EetParser().open(path).iter_records())

    assert record.record_uid == "INFO|0001|?EDID|NAME|-1"
    assert record.identity.missing == ("EDID",)


def test_large_document_yields_records_one_esp_at_a_time(tmp_path, monkeypatch) -> None:
    record_count = 10_000
    text = (
        '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n'
        + "\n".join([_RECORD] * record_count)
        + "\n</DocumentElement>\n"
    )
    path = tmp_path / "large.xml"
    path.write_text(text, encoding="utf-8")

    parsed_block_lengths: list[int] = []
    original_parse = eet_parser_module.parse_xml_block

    def track_block_parse(block: str, **kwargs):
        parsed_block_lengths.append(len(block))
        return original_parse(block, **kwargs)

    monkeypatch.setattr(eet_parser_module, "parse_xml_block", track_block_parse)
    document = EetParser().open(path)

    assert document.expected_blocks == record_count
    assert document.size_bytes > 1_000_000
    assert parsed_block_lengths == []

    records = document.iter_records()
    first = next(records)
    assert first.ordinal == 0
    assert len(parsed_block_lengths) == 1

    parsed_count = 1 + sum(1 for _ in records)

    assert parsed_count == record_count
    assert len(parsed_block_lengths) == record_count
    assert max(parsed_block_lengths) < len(document.text)


def test_control_xml_fixture_parses_all_records_and_text_values() -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / "mini_mod.xml"

    document = EetParser().open(fixture)
    records = list(document.iter_records())

    assert document.info().record_count == 11
    assert [record.ordinal for record in records] == list(range(11))
    assert records[0].identity.grup == "TES3"
    assert records[1].record_uid == "INFO|1001|agree_bad|NAME|-1"
    assert records[2].original == '<DIV ALIGN="LEFT">Hello %PCName<BR>world</DIV>'
    assert records[6].original == 'Begin test\nMessageBox "Hello %s"\nEnd test'
    assert records[6].translation == 'Begin test\nMessageBox "Привет %s"\nEnd test'
    assert records[10].original == "Rock & Roll"
    assert records[10].translation == "Рок & Ролл"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (_document_text().replace("<DocumentElement>", "<Root>").replace("</DocumentElement>", "</Root>"), "Root element"),
        (_document_text().replace("</DocumentElement>", ""), "Missing closing </DocumentElement>"),
        (_document_text().replace("</DocumentElement>", "  <ESP>\n</DocumentElement>"), "Truncated or malformed <ESP> record"),
    ],
)
def test_open_rejects_document_format_errors(tmp_path, text: str, message: str) -> None:
    path = tmp_path / "invalid-envelope.xml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(EetParseError, match=message):
        EetParser().open(path)
