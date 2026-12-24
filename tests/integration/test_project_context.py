from __future__ import annotations

from pathlib import Path

from mod_translation_qa.core.engine import QAEngine


def _write_record(path: Path, *, form_id: str, original: str, translation: str) -> None:
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>INFO</GRUP>
    <ID>{form_id}</ID>
    <EDID>shared_context_{form_id}</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>{original}</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
""",
        encoding="utf-8",
        newline="",
    )


def test_project_glossary_applies_to_records_in_every_xml(tmp_path: Path) -> None:
    project = tmp_path / "mod"
    project.mkdir()
    first = project / "first.xml"
    second = project / "second.xml"
    _write_record(first, form_id="0001", original="Ready.", translation="Готово.")
    _write_record(
        second,
        form_id="0002",
        original="QaSharedTerm",
        translation="Неверный вариант",
    )
    glossary = project / "GLOSSARY.md"
    glossary.write_text("- QaSharedTerm -> ПравильныйВариант\n", encoding="utf-8")

    result = QAEngine("morrowind").check_project(
        [first, second],
        analyzers={"terminology"},
        progress=False,
    )

    issue = next(issue for issue in result.issues if issue.rule_id == "missing_approved_term")
    assert issue.file_path == str(second.resolve())
    assert issue.suggestion == "ПравильныйВариант"
    assert any(item.path == str(glossary.resolve()) for item in result.context_files)
    assert result.files == [str(first.resolve()), str(second.resolve())]
