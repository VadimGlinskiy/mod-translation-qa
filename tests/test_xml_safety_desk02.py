from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.core.exceptions import EetWriteError
from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit
from mod_translation_qa.services import EditingService, ServiceError

_ALL_PROFILES = ("morrowind", "oblivion", "skyrim", "fallout3", "vegas", "fallout4")


def _matrix_xml(*, encoding: str = "utf-8", newline: str = "\r\n", mixed: bool = False) -> str:
    nl2 = "\n" if mixed else newline
    long_book = "Абзац книги с буквицей и %PCName. " * 20
    return (
        f'<?xml version="1.0" encoding="{encoding}"?>{newline}'
        f"<!-- untouched comment -->{nl2}"
        f"<DocumentElement>{newline}"
        f'  <ESP attr="keep"><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DupLine</EDID>'
        f"<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
        f"<CUSTOM>keep_me</CUSTOM>"
        f"<ORIGINAL>Hello &#x2; friend\\nNext</ORIGINAL>"
        f"<TRADUIT>Привет &#x2; друг\\nДалее</TRADUIT></ESP>{nl2}"
        f"  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DupLine</EDID>"
        f"<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
        f"<ORIGINAL>Second duplicate</ORIGINAL>"
        f"<TRADUIT>Второй дубль</TRADUIT></ESP>{newline}"
        f"  <ESP><GRUP>BOOK</GRUP><ID>00000002</ID><EDID>LongBook</EDID>"
        f"<CHAMP>DESC</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
        f"<ORIGINAL>Book text</ORIGINAL>"
        f"<TRADUIT>{long_book}</TRADUIT></ESP>{newline}"
        f"  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>EmptyTrad</EDID>"
        f"<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>0</STATUS>"
        f"<ORIGINAL>Untranslated</ORIGINAL>"
        f"<TRADUIT/></ESP>{newline}"
        f"  <ESP><GRUP>SCPT</GRUP><ID>00000004</ID><EDID>GuardScript</EDID>"
        f"<CHAMP>SCTX</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
        f'<ORIGINAL>MessageBox "Test"</ORIGINAL>'
        f'<TRADUIT>MessageBox "Тест"</TRADUIT></ESP>{newline}'
        f"</DocumentElement>{newline}"
    )


@pytest.mark.parametrize("profile_id", _ALL_PROFILES)
def test_byte_preserving_edit_all_profiles(tmp_path: Path, profile_id: str) -> None:
    xml_path = tmp_path / f"{profile_id}_matrix.xml"
    raw = b"\xef\xbb\xbf" + _matrix_xml(encoding="utf-8", mixed=True).encode("utf-8")
    xml_path.write_bytes(raw)

    parser = EetParser()
    doc = parser.open(xml_path)
    records = list(doc.iter_records())
    assert len(records) == 5
    # Duplicate IDs are disambiguated by occurrence
    assert records[0].record_id != records[1].record_id
    # Empty self-closing tag and unknown field preserved
    assert records[3].translation == ""
    assert records[0].fields.get("CUSTOM") == "keep_me"

    target = records[1]
    new_val = "Изменённый дубль"
    edit = TextEdit(
        record_ordinal=target.ordinal,
        record_id=target.record_id,
        fragment_start=0,
        fragment_end=len(target.translation),
        before_fragment=target.translation,
        after_fragment=new_val,
        before_text=target.translation,
        after_text=new_val,
        rule_id="desk02_test",
        level="review",
    )
    res = EetWriter(parser).apply(
        xml_path,
        [edit],
        expected_file_sha256=doc.raw_sha256,
        backup_dir=tmp_path / ".qa_backups",
        journal_dir=tmp_path / ".qa_journal",
    )
    assert res.updated == 1
    assert res.backup_path and res.backup_path.is_file()
    assert res.journal_path and res.journal_path.is_file()

    after_bytes = xml_path.read_bytes()
    assert after_bytes.startswith(b"\xef\xbb\xbf")
    # Every byte outside the replaced <TRADUIT> body is 100% identical
    old_frag = "Второй дубль".encode("utf-8")
    new_frag = new_val.encode("utf-8")
    assert after_bytes == raw.replace(old_frag, new_frag, 1)


def test_cp1251_preserves_encoding_and_rejects_unencodable_with_position(tmp_path: Path) -> None:
    xml_path = tmp_path / "cp1251_mod.xml"
    raw = _matrix_xml(encoding="windows-1251", newline="\r\n").encode("cp1251")
    xml_path.write_bytes(raw)
    before_sha = sha256_bytes(raw)

    parser = EetParser()
    doc = parser.open(xml_path)
    target = next(iter(doc.iter_records()))

    bad_edit = TextEdit(
        record_ordinal=target.ordinal,
        record_id=target.record_id,
        fragment_start=0,
        fragment_end=len(target.translation),
        before_fragment=target.translation,
        after_fragment="Привет \u2603 друг",  # snowman cannot be encoded in cp1251
        before_text=target.translation,
        after_text="Привет \u2603 друг",
        rule_id="desk02_cp1251",
        level="review",
    )
    with pytest.raises(EetWriteError) as exc:
        EetWriter(parser).apply(xml_path, [bad_edit], expected_file_sha256=doc.raw_sha256)
    msg = str(exc.value)
    assert "U+2603" in msg
    assert "cp1251" in msg
    assert "line " in msg and "column " in msg
    # Source file untouched
    assert sha256_bytes(xml_path.read_bytes()) == before_sha


def test_readonly_mode_and_sha_conflict(tmp_path: Path) -> None:
    xml_path = tmp_path / "ro_mod.xml"
    raw = _matrix_xml(encoding="utf-8", newline="\n").encode("utf-8")
    xml_path.write_bytes(raw)
    before_sha = sha256_bytes(raw)

    ro_editor = EditingService(xml_path, read_only=True)
    rec = next(iter(EetParser().iter_records(xml_path)))
    with pytest.raises(ServiceError) as exc:
        ro_editor.apply_single_edit(rec.record_id, "Новое значение", recheck=False)
    assert exc.value.code == "forbidden"
    with pytest.raises(ServiceError) as exc_bulk:
        ro_editor.preview_or_apply_bulk_replace("Второй", "Третий", dry_run=False)
    assert exc_bulk.value.code == "forbidden"

    # Mismatched file SHA refuses to write
    with pytest.raises(EetWriteError):
        EetWriter().apply(
            xml_path,
            [
                TextEdit(
                    record_ordinal=rec.ordinal,
                    record_id=rec.record_id,
                    fragment_start=0,
                    fragment_end=len(rec.translation),
                    before_fragment=rec.translation,
                    after_fragment="Другое",
                    before_text=rec.translation,
                    after_text="Другое",
                    rule_id="sha_test",
                    level="review",
                )
            ],
            expected_file_sha256="0" * 64,
        )
    assert sha256_bytes(xml_path.read_bytes()) == before_sha
