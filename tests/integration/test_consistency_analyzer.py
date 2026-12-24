from __future__ import annotations

from pathlib import Path

from mod_translation_qa.core.engine import QAEngine


def _write_book(path: Path, *, form_id: str, translation: str) -> None:
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>BOOK</GRUP>
    <ID>{form_id}</ID>
    <EDID>qa_repeated_book_line_{form_id}</EDID>
    <CHAMP>TEXT</CHAMP>
    <ORIGINAL>The ancient gate is open and waiting for every traveler.</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
""",
        encoding="utf-8",
        newline="",
    )


def test_consistency_checks_same_original_across_xml_files(tmp_path: Path) -> None:
    first = tmp_path / "first.xml"
    second = tmp_path / "second.xml"
    _write_book(first, form_id="0001", translation="Древние врата открыты для путников.")
    _write_book(second, form_id="0002", translation="Старинные ворота открыты для путников.")

    result = QAEngine("morrowind").check_project(
        [first, second],
        analyzers={"consistency"},
        progress=False,
    )

    issue = next(issue for issue in result.issues if issue.rule_id == "inconsistent_translation")
    assert issue.file_path == str(first.resolve())
    examples = issue.context["variants"]
    assert {example["file_path"] for example in examples} == {
        str(first.resolve()),
        str(second.resolve()),
    }


def test_consistency_ignores_russian_case_inflection_differences(tmp_path: Path) -> None:
    first = tmp_path / "singular.xml"
    second = tmp_path / "plural.xml"
    _write_book(first, form_id="0001", translation="Древняя башня охраняет проход.")
    _write_book(second, form_id="0002", translation="Древние башни охраняют проход.")

    result = QAEngine("morrowind").check_project(
        [first, second],
        analyzers={"consistency"},
        progress=False,
    )

    assert not [issue for issue in result.issues if issue.rule_id == "inconsistent_translation"]
