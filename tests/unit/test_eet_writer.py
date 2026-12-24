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
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    backup_dir = tmp_path / "backups"

    result = EetWriter().apply(
        path,
        [_edit(record, "Новый перевод")],
        expected_file_sha256=doc.raw_sha256,
        backup_dir=backup_dir,
    )

    expected_bytes = original_bytes.replace(
        "<TRADUIT>Старый перевод</TRADUIT>".encode("utf-8"),
        "<TRADUIT>Новый перевод</TRADUIT>".encode("utf-8"),
        1,
    )
    assert result.updated == 1
    assert result.backup_path is not None
    assert result.backup_path.read_bytes() == original_bytes
    assert path.read_bytes() == expected_bytes
    written_record = next(EetParser().open(path).iter_records())
    assert written_record.translation == "Новый перевод"
    assert written_record.status == "50"


def test_writer_applies_sparse_edits_after_unedited_records(tmp_path) -> None:
    records_xml = "".join(
        f"""<ESP><GRUP>INFO</GRUP><ID>{index:04}</ID><EDID>item{index}</EDID>
<CHAMP>FULL</CHAMP><ORIGINAL>Text {index}</ORIGINAL><TRADUIT>Old {index}</TRADUIT>
<INDEX>-1</INDEX><STATUS>50</STATUS></ESP>"""
        for index in range(5)
    )
    path = tmp_path / "sparse-edits.xml"
    path.write_text(f"<DocumentElement>{records_xml}</DocumentElement>", encoding="utf-8")
    doc = EetParser().open(path)
    records = list(doc.iter_records())

    result = EetWriter().apply(
        path,
        [_edit(records[0], "First changed"), _edit(records[4], "Last changed")],
        expected_file_sha256=doc.raw_sha256,
    )

    written = list(EetParser().open(path).iter_records())
    assert result.updated == 2
    assert [written[0].translation, written[4].translation] == ["First changed", "Last changed"]


def _xml_bytes(translation: str, status: str = "50") -> bytes:
    text = f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0001</ID>
    <EDID>hello</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Old text</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>{status}</STATUS>
  </ESP>
</DocumentElement>
"""
    return text.encode("utf-8")


def test_writer_never_changes_status_for_any_existing_value(tmp_path) -> None:
    for status in ("50", "80", "99"):
        path = tmp_path / f"status-{status}.xml"
        path.write_bytes(_xml_bytes("Старый перевод", status=status))
        doc = EetParser().open(path)
        record = next(doc.iter_records())

        EetWriter().apply(
            path,
            [_edit(record, "Новый перевод")],
            expected_file_sha256=doc.raw_sha256,
        )

        written = next(EetParser().open(path).iter_records())
        assert written.status == status


def test_writer_verifies_temp_before_atomic_replace(tmp_path, monkeypatch) -> None:
    import mod_translation_qa.parsers.eet_writer as writer_module

    path = tmp_path / "atomic.xml"
    original_bytes = _xml_bytes("Старый перевод")
    path.write_bytes(original_bytes)
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    replace = writer_module.os.replace
    observed = []

    def inspect_then_replace(source, destination) -> None:
        temporary = Path(source)
        target = Path(destination)
        assert temporary.exists()
        assert target.read_bytes() == original_bytes
        assert next(EetParser().open(temporary).iter_records()).translation == "Новый перевод"
        observed.append((temporary, target))
        replace(source, destination)

    monkeypatch.setattr(writer_module.os, "replace", inspect_then_replace)
    result = EetWriter().apply(
        path, [_edit(record, "Новый перевод")], expected_file_sha256=doc.raw_sha256
    )

    assert result.updated == 1
    assert len(observed) == 1
    assert not observed[0][0].exists()
    assert observed[0][1] == path
    assert next(EetParser().open(path).iter_records()).translation == "Новый перевод"


def test_writer_refuses_source_changed_before_replace(tmp_path, monkeypatch) -> None:
    import pytest

    from mod_translation_qa.core.exceptions import EetWriteError

    path = tmp_path / "changed.xml"
    original_bytes = _xml_bytes("Старый перевод")
    changed_bytes = _xml_bytes("Внешнее изменение")
    path.write_bytes(original_bytes)
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    writer = EetWriter()
    verify = writer._verify

    def change_source_after_temp_verification(original, written, expected_new, expected_count) -> None:
        verify(original, written, expected_new, expected_count)
        path.write_bytes(changed_bytes)

    monkeypatch.setattr(writer, "_verify", change_source_after_temp_verification)

    with pytest.raises(EetWriteError, match="changed"):
        writer.apply(path, [_edit(record, "Новый перевод")], expected_file_sha256=doc.raw_sha256)

    assert path.read_bytes() == changed_bytes
    assert list(tmp_path.glob("*.tmp")) == []


def test_writer_refuses_file_changed_since_analysis(tmp_path) -> None:
    import pytest

    from mod_translation_qa.core.exceptions import EetWriteError

    path = tmp_path / "stale.xml"
    path.write_bytes(_xml_bytes("Старый перевод"))
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    changed_bytes = _xml_bytes("Внешнее изменение")
    path.write_bytes(changed_bytes)

    with pytest.raises(EetWriteError, match="changed since QA run"):
        EetWriter().apply(path, [_edit(record, "Новый перевод")], expected_file_sha256=doc.raw_sha256)

    assert path.read_bytes() == changed_bytes


def test_writer_refuses_backup_that_does_not_match_checked_source(tmp_path, monkeypatch) -> None:
    import pytest

    import mod_translation_qa.parsers.eet_writer as writer_module
    from mod_translation_qa.core.exceptions import EetWriteError

    path = tmp_path / "backup-race.xml"
    original_bytes = _xml_bytes("Исходный перевод")
    path.write_bytes(original_bytes)
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    real_copy2 = writer_module.shutil.copy2

    def copy_changed_source(source, destination):
        result = real_copy2(source, destination)
        Path(destination).write_bytes(_xml_bytes("другой файл"))
        return result

    monkeypatch.setattr(writer_module.shutil, "copy2", copy_changed_source)

    with pytest.raises(EetWriteError, match="Backup hash does not match"):
        EetWriter().apply(
            path,
            [_edit(record, "Новый перевод")],
            expected_file_sha256=doc.raw_sha256,
            backup_dir=tmp_path / "backups",
        )

    assert path.read_bytes() == original_bytes
    assert list((tmp_path / "backups").iterdir()) == []
    assert list(tmp_path.glob("*.tmp")) == []


def test_writer_cleans_temporary_file_when_interrupted_before_replace(tmp_path, monkeypatch) -> None:
    import pytest

    path = tmp_path / "interrupted.xml"
    original_bytes = _xml_bytes("Исходный перевод")
    path.write_bytes(original_bytes)
    doc = EetParser().open(path)
    record = next(doc.iter_records())
    writer = EetWriter()

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(writer, "_verify", interrupt)

    with pytest.raises(KeyboardInterrupt):
        writer.apply(
            path,
            [_edit(record, "Новый перевод")],
            expected_file_sha256=doc.raw_sha256,
            backup_dir=tmp_path / "backups",
        )

    assert path.read_bytes() == original_bytes
    assert list(tmp_path.glob("*.tmp")) == []


def test_writer_reports_journal_result_failure_without_misreporting_xml_write(tmp_path, monkeypatch) -> None:
    import mod_translation_qa.parsers.eet_writer as writer_module

    path = tmp_path / "journal-result.xml"
    path.write_bytes(_xml_bytes("Исходный перевод"))
    doc = EetParser().open(path)
    record = next(doc.iter_records())

    def fail_journal(*args, **kwargs):
        raise OSError("journal is read-only")

    monkeypatch.setattr(writer_module, "append_result", fail_journal)
    result = EetWriter().apply(
        path,
        [_edit(record, "Новый перевод")],
        expected_file_sha256=doc.raw_sha256,
        backup_dir=tmp_path / "backups",
        journal_dir=tmp_path / "journal",
        run_id="journal-failure",
    )

    assert result.updated == 1
    assert result.journal_error is not None
    assert next(EetParser().open(path).iter_records()).translation == "Новый перевод"

def test_writer_expands_empty_translation_and_escapes_text(tmp_path) -> None:
    text = """<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>0002</ID>
    <EDID>empty</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Empty before</ORIGINAL>
    <TRADUIT />
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    path = tmp_path / "empty.xml"
    original_bytes = text.replace("\n", "\r\n").encode("utf-8")
    path.write_bytes(original_bytes)
    record = next(EetParser().open(path).iter_records())
    after_text = 'A & B <C> > "quoted" and \'apostrophe\'\nnext line'

    result = EetWriter().apply(
        path, [_edit(record, after_text)], expected_file_sha256=EetParser().open(path).raw_sha256
    )

    expected_fragment = (
        '<TRADUIT>A &amp; B &lt;C&gt; &gt; "quoted" and \'apostrophe\'\r\nnext line</TRADUIT>'
    ).encode("utf-8")
    written = path.read_bytes()
    assert result.updated == 1
    assert b"<TRADUIT />" not in written
    assert expected_fragment in written
    assert next(EetParser().open(path).iter_records()).translation == after_text
