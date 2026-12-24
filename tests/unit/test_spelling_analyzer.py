from __future__ import annotations

from pathlib import Path

from mod_translation_qa.analyzers.spelling import SpellingAnalyzer
from mod_translation_qa.core.models import Severity
from mod_translation_qa.core.services import HunspellService
from mod_translation_qa.dictionaries.exceptions import ExceptionEntry
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.dictionaries.proper_names import ProperNameEntry
from mod_translation_qa.context.models import GlossaryEntry, ProjectContext


def _write_dictionary(tmp_path: Path) -> Path:
    base = tmp_path / "custom_ru"
    base.with_suffix(".aff").write_text("SET UTF-8\n", encoding="utf-8")
    base.with_suffix(".dic").write_text("2\nпривет\nпроверенное\n", encoding="utf-8")
    return base.with_suffix(".aff")


def test_hunspell_loads_user_dictionary_and_checks_words(tmp_path) -> None:
    service = HunspellService(_write_dictionary(tmp_path))

    assert service.available is True
    assert service.status == "ok"
    assert service.lookup("Привет") is True
    assert service.lookup("абырвалг") is False


def test_spelling_analyzer_reports_word_missing_from_user_dictionary(context, make_record, tmp_path) -> None:
    context.services.hunspell = HunspellService(_write_dictionary(tmp_path))
    record = make_record("Hello.", "Привет абырвалг.")

    issues = [
        issue
        for issue in SpellingAnalyzer().analyze(record, context)
        if issue.rule_id == "hunspell_unknown_word"
    ]

    assert len(issues) == 1
    assert issues[0].original_fragment == "абырвалг"
    assert issues[0].severity == Severity.INFO


def test_profile_allowed_word_is_ignored_by_hunspell(context, make_record, tmp_path) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.exceptions.allowed_words.append("абырвалг")
    context.dictionaries = DictionaryManager(context.profile)
    context.services.hunspell = HunspellService(_write_dictionary(tmp_path))
    record = make_record("Hello.", "Привет абырвалг.")

    issues = [
        issue
        for issue in SpellingAnalyzer().analyze(record, context)
        if issue.rule_id == "hunspell_unknown_word"
    ]

    assert issues == []


def test_project_glossary_words_are_ignored_by_hunspell(context, make_record, tmp_path) -> None:
    project_context = ProjectContext(
        glossary=[
            GlossaryEntry(
                source="Custom creature",
                canonical="Ксирратор",
                origin="glossary.json",
            )
        ]
    )
    context.dictionaries = DictionaryManager(context.profile, project_context)
    context.services.hunspell = HunspellService(_write_dictionary(tmp_path))
    record = make_record("A creature.", "Ксирратор")

    issues = [
        issue
        for issue in SpellingAnalyzer().analyze(record, context)
        if issue.rule_id == "hunspell_unknown_word"
    ]

    assert issues == []


def test_approved_game_name_variant_is_ignored_by_hunspell(context, make_record, tmp_path) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.proper_names.names.append(
        ProperNameEntry(
            canonical="Ксирратор",
            source="Xirrator",
            allowed_variants=["Ксирраторр"],
        )
    )
    context.dictionaries = DictionaryManager(context.profile)
    context.services.hunspell = HunspellService(_write_dictionary(tmp_path))
    record = make_record("Xirrator.", "Ксирраторр")

    issues = [
        issue
        for issue in SpellingAnalyzer().analyze(record, context)
        if issue.rule_id == "hunspell_unknown_word"
    ]

    assert issues == []


def test_profile_exception_can_scope_to_hunspell_rule(profile) -> None:
    profile = profile.model_copy(deep=True)
    profile.exceptions.entries = [
        ExceptionEntry(pattern=r"абырвалг", scope="hunspell_unknown_word", note="Approved game term")
    ]
    dictionaries = DictionaryManager(profile)

    assert dictionaries.is_excepted("spelling", "hunspell_unknown_word", "Привет абырвалг", "абырвалг") is True
    assert dictionaries.is_excepted("spelling", "lt_spelling", "Привет абырвалг", "абырвалг") is False


def test_missing_hunspell_dictionary_is_unavailable_without_false_errors(tmp_path) -> None:
    service = HunspellService(tmp_path / "missing.aff")

    assert service.available is False
    assert service.status == "unavailable"
    assert service.lookup("абырвалг") is True
    assert service.suggest("абырвалг") == []
