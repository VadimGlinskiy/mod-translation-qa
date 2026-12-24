from __future__ import annotations

import pytest

from mod_translation_qa.context import ContextDiscovery, PRIORITY_ORDER, ProjectContext, merge_context
from mod_translation_qa.context.models import GlossaryEntry
from mod_translation_qa.dictionaries.terminology import TerminologyEntry


def _term(priority: str, target: str) -> TerminologyEntry:
    return TerminologyEntry(
        source="Ashlander",
        target=target,
        origin=f"{priority} source",
        priority=priority,
    )


def _context(priority: str, target: str) -> ProjectContext:
    return ProjectContext(
        glossary=[
            GlossaryEntry(
                source="Ashlander",
                canonical=target,
                origin=f"{priority} source",
                priority=priority,
            )
        ]
    )


def test_source_priority_order_is_explicit() -> None:
    priorities = ["user", "canon", "project", "micro", "plot", "profile", "bdd", "tm"]

    assert [PRIORITY_ORDER[name] for name in priorities] == sorted(
        PRIORITY_ORDER[name] for name in priorities
    )


@pytest.mark.parametrize(
    ("higher", "lower"),
    [
        ("user", "canon"),
        ("canon", "project"),
        ("project", "micro"),
        ("micro", "plot"),
        ("plot", "profile"),
        ("profile", "bdd"),
        ("bdd", "tm"),
        ("tm", "heuristic"),
    ],
)
def test_higher_priority_context_wins_over_lower_priority_source(higher, lower) -> None:
    context = _context(higher, "Данмер")

    merged = merge_context([_term(lower, "Тёмный эльф")], context)

    assert len(merged) == 1
    assert merged[0].target == "Данмер"
    assert merged[0].priority == higher


@pytest.mark.parametrize(
    ("lower", "higher"),
    [
        ("canon", "user"),
        ("project", "canon"),
        ("micro", "project"),
        ("plot", "micro"),
        ("profile", "plot"),
        ("bdd", "profile"),
        ("tm", "bdd"),
        ("heuristic", "tm"),
    ],
)
def test_lower_priority_context_cannot_override_higher_priority_profile_term(lower, higher) -> None:
    context = _context(lower, "Данмер")

    merged = merge_context([_term(higher, "Тёмный эльф")], context)

    assert len(merged) == 1
    assert merged[0].target == "Тёмный эльф"
    assert merged[0].priority == higher


def test_equal_priority_conflict_keeps_first_value_and_records_both_sources() -> None:
    context = _context("project", "Данмер")
    profile_term = _term("project", "Тёмный эльф").model_copy(update={"origin": "mod glossary"})

    merged = merge_context([profile_term], context)

    assert merged[0].target == "Тёмный эльф"
    assert len(context.conflicts) == 1
    conflict = context.conflicts[0]
    assert conflict.origin_a == "mod glossary"
    assert conflict.origin_b == "project source"
    assert conflict.priority_a == conflict.priority_b == "project"


def test_duplicate_source_whitespace_and_case_do_not_create_two_terms() -> None:
    context = ProjectContext(
        glossary=[
            GlossaryEntry(
                source="ashlander",
                canonical="Данмер",
                origin="user decision",
                priority="user",
            )
        ]
    )

    merged = merge_context([TerminologyEntry(source=" Ashlander ", target="Тёмный эльф")], context)

    assert len(merged) == 1
    assert merged[0].target == "Данмер"
    assert merged[0].priority == "user"


def test_same_source_in_different_groups_is_preserved_as_contextual_homonym(profile) -> None:
    from mod_translation_qa.dictionaries.manager import DictionaryManager

    profile = profile.model_copy(deep=True)
    profile.terminology.terms.append(
        TerminologyEntry(source="Axe", target="Топор", origin="profile")
    )
    context = ProjectContext(
        glossary=[
            GlossaryEntry(
                source="Axe",
                canonical="Секира",
                groups=["INFO"],
                origin="mod glossary",
                priority="project",
            )
        ]
    )

    dictionaries = DictionaryManager(profile, context)
    info = dictionaries.terminology_matches("Axe", grup="INFO", champ="NAME")
    other = dictionaries.terminology_matches("Axe", grup="DIAL", champ="NAME")

    assert [match.entry.target for match in info] == ["Секира"]
    assert [match.entry.target for match in other] == ["Топор"]


def test_chunk_glossary_is_recorded_as_micro_priority(tmp_path) -> None:
    xml_path = tmp_path / "mod.esp.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    (chunks / "area_glossary.md").write_text(
        "# Mod - Area terms\n\n- Ashlander -> Данмер\n",
        encoding="utf-8",
    )

    context = ContextDiscovery().discover(xml_path, tmp_path)

    assert len(context.glossary) == 1
    assert context.glossary[0].priority == "micro"


def test_discovery_loads_master_canon_and_chunk_glossaries_with_priority(tmp_path) -> None:
    project = tmp_path / "TestMod"
    project.mkdir()
    xml_path = project / "TestMod.esp.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    (project / "GLOSSARY.md").write_text(
        "# Mod Master Glossary\n\n- [ACTI] Shrine -> Святилище\n",
        encoding="utf-8",
    )
    (project / "CANON_GLOSSARY.md").write_text(
        "# Canon\n\n- Vivec -> Вивек\n",
        encoding="utf-8",
    )
    (project / "glossary.json").write_text(
        '{"npc_001": {"orig": "Celia of Addor", "ru": "Селия из Аддора", '
        '"grup": "NPC_", "sex": "Ж"}}',
        encoding="utf-8",
    )
    chunks = project / "chunks"
    chunks.mkdir()
    (chunks / "scripts_glossary.md").write_text(
        "# Micro glossary\n\n- [SCPT] Door -> Дверь\n",
        encoding="utf-8",
    )

    context = ContextDiscovery().discover(xml_path, project)

    found = {entry.source: entry for entry in context.glossary}
    assert found["Shrine"].priority == "project"
    assert found["Vivec"].priority == "canon"
    assert found["Door"].priority == "micro"
    assert found["Celia of Addor"].canonical == "Селия из Аддора"
    assert found["Celia of Addor"].groups == ["NPC_"]
    assert found["Celia of Addor"].gender == "femn"


def test_context_resolution_keeps_same_source_for_distinct_groups(tmp_path) -> None:
    xml_path = tmp_path / "mod.esp.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    (tmp_path / "GLOSSARY.md").write_text(
        "# Mod Master Glossary\n\n- Door -> Дверь\n- [SCPT] Door -> Дверца\n",
        encoding="utf-8",
    )

    context = ContextDiscovery().discover(xml_path, tmp_path)

    assert {(entry.canonical, tuple(entry.groups)) for entry in context.glossary} == {
        ("Дверь", ()),
        ("Дверца", ("SCPT",)),
    }


@pytest.mark.parametrize("filename", ["PLOT_SUMMARY.md", "Plot Summary.md"])
def test_plot_summary_discovery_keeps_paragraphs_and_source(filename, tmp_path) -> None:
    xml_path = tmp_path / "mod.esp.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    (tmp_path / filename).write_text(
        "# История мода\n\n"
        "## Завязка\n"
        "Герой вступает в Орден и встречает Элиаса.\n"
        "Продолжение описания на следующей строке.\n\n"
        "## Глоссарий\n"
        "- [INFO] Ashlander -> Эшлендер\n\n"
        "## Тон и обращение\n"
        "К игроку обращаются на ты.\n",
        encoding="utf-8",
    )

    context = ContextDiscovery().discover(xml_path, tmp_path)

    assert len(context.plot_facts) == 3
    assert all(fact.origin == filename for fact in context.plot_facts)
    assert "Продолжение описания" in context.plot_facts[0].fact
    assert context.plot_facts[0].subject == "Завязка"
    assert context.glossary[0].source == "Ashlander"
    assert context.glossary[0].priority == "plot"
    assert context.style_notes == ["К игроку обращаются на ты."]


def test_discovery_records_translator_artifact_files(tmp_path) -> None:
    xml_path = tmp_path / "mod.esp.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    (tmp_path / "manifest.json").write_text('{"mod_xml": "mod.esp.xml"}', encoding="utf-8")
    (tmp_path / "orig_backup.xml").write_text("<DocumentElement />", encoding="utf-8")
    (tmp_path / "dups.json").write_text("{}", encoding="utf-8")
    (tmp_path / "status_issues.json").write_text("{}", encoding="utf-8")
    (tmp_path / "_1c_refs.json").write_text("{}", encoding="utf-8")
    (tmp_path / "audit_report.json").write_text("{}", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    (output / "INFO_0001.json").write_text("{}", encoding="utf-8")

    context = ContextDiscovery().discover(xml_path, tmp_path)

    found = {item.file_name: item.kind for item in context.files}
    assert found == {
        "_1c_refs.json": "one_c_references",
        "audit_report.json": "translator_audit_report",
        "dups.json": "translator_duplicates",
        "INFO_0001.json": "translator_output",
        "manifest.json": "translator_manifest",
        "orig_backup.xml": "original_backup",
        "status_issues.json": "translator_status_issues",
    }
