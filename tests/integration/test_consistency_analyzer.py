from __future__ import annotations

from pathlib import Path

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.dictionaries.proper_names import ProperNameEntry
from mod_translation_qa.profiles.loader import load_profile


def _write_book(
    path: Path,
    *,
    form_id: str,
    translation: str,
    original: str = "The ancient gate is open and waiting for every traveler.",
) -> None:
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>BOOK</GRUP>
    <ID>{form_id}</ID>
    <EDID>qa_repeated_book_line_{form_id}</EDID>
    <CHAMP>TEXT</CHAMP>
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


def test_consistency_accepts_approved_term_variant(tmp_path: Path) -> None:
    first = tmp_path / "canonical.xml"
    second = tmp_path / "variant.xml"
    original = "Imperial Cult protects the ancient gate from every danger."
    _write_book(first, form_id="0001", original=original, translation="Имперский культ защищает древние врата.")
    _write_book(second, form_id="0002", original=original, translation="Культ Империи защищает древние врата.")

    result = QAEngine("morrowind").check_project(
        [first, second],
        analyzers={"consistency"},
        progress=False,
    )

    assert not [issue for issue in result.issues if issue.rule_id == "inconsistent_translation"]


def test_consistency_accepts_approved_proper_name_spelling_variant(tmp_path: Path) -> None:
    first = tmp_path / "canonical.xml"
    second = tmp_path / "variant.xml"
    original = "Drizzt is waiting at the gate until midnight."
    _write_book(first, form_id="0001", original=original, translation="Дризт ждёт у ворот до полуночи.")
    _write_book(second, form_id="0002", original=original, translation="Дризд ждёт у ворот до полуночи.")
    profile = load_profile("morrowind")
    profile.proper_names.names.append(
        ProperNameEntry(canonical="Дризт", source="Drizzt", allowed_variants=["Дризд"])
    )

    result = QAEngine(profile).check_project(
        [first, second],
        analyzers={"consistency"},
        progress=False,
    )

    assert not [issue for issue in result.issues if issue.rule_id == "inconsistent_translation"]


def test_consistency_accepts_approved_location_spelling_variant(tmp_path: Path) -> None:
    first = tmp_path / "canonical.xml"
    second = tmp_path / "variant.xml"
    original = "Balmora is the largest settlement in the region of the ancient gate."
    _write_book(first, form_id="0001", original=original, translation="Балмора — крупнейшее поселение.")
    _write_book(second, form_id="0002", original=original, translation="Бальмора — крупнейшее поселение.")
    profile = load_profile("morrowind")
    profile.proper_names.names.append(
        ProperNameEntry(canonical="Балмора", source="Balmora", allowed_variants=["Бальмора"])
    )

    result = QAEngine(profile).check_project(
        [first, second],
        analyzers={"consistency"},
        progress=False,
    )

    assert not [issue for issue in result.issues if issue.rule_id == "inconsistent_translation"]
