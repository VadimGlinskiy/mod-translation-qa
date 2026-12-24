from __future__ import annotations

from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.models import ProjectContext, ReferencePair
from mod_translation_qa.dictionaries.manager import DictionaryManager


def test_reference_pair_lookup_prefers_bdd_over_tm(profile) -> None:
    context = ProjectContext(
        reference_pairs=[
            ReferencePair(
                group="BOOK",
                champ="TEXT",
                original="Ancient gate",
                translation="Вариант ТМ",
                source_kind="tm",
                origin="tm.sqlite",
                priority="tm",
            ),
            ReferencePair(
                group="BOOK",
                champ="TEXT",
                original="Ancient gate",
                translation="Вариант BDD",
                source_kind="bdd",
                origin="bdd.sqlite",
                priority="bdd",
            ),
        ]
    )
    dictionaries = DictionaryManager(profile, context)

    references = dictionaries.reference_pairs_for("Ancient gate", "BOOK", "TEXT")

    assert [pair.translation for pair in references] == ["Вариант BDD"]


def test_context_discovery_reports_empty_tm_without_creating_tables(tmp_path) -> None:
    work = tmp_path / "translator" / "work"
    work.mkdir(parents=True)
    xml_path = work / "mod.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    tm_path = tmp_path / "translator" / "data" / "tm.sqlite"
    tm_path.parent.mkdir()
    tm_path.touch()

    context = ContextDiscovery().discover(xml_path)

    assert not context.reference_pairs
    assert any("Пустая база tm.sqlite" in warning for warning in context.warnings)
    assert tm_path.stat().st_size == 0
