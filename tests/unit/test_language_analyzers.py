from __future__ import annotations

from types import SimpleNamespace

from mod_translation_qa.profiles.base import AnalyzerConfig
from mod_translation_qa.analyzers.grammar import GrammarAnalyzer
from mod_translation_qa.analyzers.morphology import MorphologyAnalyzer
from mod_translation_qa.analyzers.spelling import SpellingAnalyzer
from mod_translation_qa.dictionaries.exceptions import ExceptionEntry
from mod_translation_qa.dictionaries.manager import DictionaryManager


class CapturingLanguageTool:
    def __init__(self, matches=()) -> None:
        self.matches = list(matches)
        self.checked_texts: list[str] = []

    def check(self, text: str):
        self.checked_texts.append(text)
        return self.matches


def test_grammar_analyzer_masks_placeholders_before_check_and_keeps_source_offsets(
    context, make_record
) -> None:
    text = "Иди {0} домой."
    start = text.index("домой")
    tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="GRAMMAR",
                rule_id="TestGrammarRule",
                message="Проверьте фразу",
                offset=start,
                error_length=len("домой"),
                replacements=["домой"],
            )
        ]
    )
    context.services.language_tool = tool
    record = make_record("Go home.", text)

    issues = list(GrammarAnalyzer().analyze(record, context))

    assert len(tool.checked_texts) == 1
    assert len(tool.checked_texts[0]) == len(text)
    assert tool.checked_texts[0][text.index("{0}") : text.index("{0}") + 3] == "   "
    assert len(issues) == 1
    assert issues[0].original_fragment == "домой"


def test_grammar_analyzer_reports_a_real_agreement_error(context, make_record) -> None:
    text = "Девочка пришёл домой."
    start = text.index("пришёл")
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="GRAMMAR",
                rule_id="SoglasovanieNN_Verb",
                message="Нарушено согласование подлежащего и сказуемого",
                offset=start,
                error_length=len("пришёл"),
                replacements=["пришла"],
            )
        ]
    )

    issues = list(GrammarAnalyzer().analyze(make_record("The girl came home.", text), context))

    assert len(issues) == 1
    assert issues[0].original_fragment == "пришёл"
    assert issues[0].suggestion == "пришла"


def test_grammar_analyzer_accepts_a_correct_russian_phrase(context, make_record) -> None:
    context.services.language_tool = CapturingLanguageTool()

    issues = list(
        GrammarAnalyzer().analyze(
            make_record("The girl came home.", "Девочка пришла домой."),
            context,
        )
    )

    assert issues == []


def test_spelling_analyzer_masks_profile_variables_before_language_tool(
    context, make_record
) -> None:
    text = "Имя @Игрок@ сохранено."
    context.profile.rules.placeholder_patterns.append(r"@[^@]+@")
    tool = CapturingLanguageTool()
    context.services.language_tool = tool
    analyzer = SpellingAnalyzer(AnalyzerConfig(options={"use_hunspell": False}))
    record = make_record("Name @Player@ saved.", text)

    issues = list(analyzer.analyze(record, context))

    start = text.index("@Игрок@")
    assert tool.checked_texts[0][start : start + len("@Игрок@")] == " " * len("@Игрок@")
    assert issues == []


def test_spelling_analyzer_reports_a_real_russian_typo(context, make_record) -> None:
    text = "Привет абырвалг."
    start = text.index("абырвалг")
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="TYPOS",
                rule_id="MORFOLOGIK_RULE_RU_RU",
                message="Возможно, опечатка",
                offset=start,
                error_length=len("абырвалг"),
                replacements=["абракадабра"],
            )
        ]
    )
    analyzer = SpellingAnalyzer(AnalyzerConfig(options={"use_hunspell": False}))

    issues = list(analyzer.analyze(make_record("Hello.", text), context))

    assert len(issues) == 1
    assert issues[0].original_fragment == "абырвалг"
    assert issues[0].suggestion == "абракадабра"


def test_spelling_analyzer_accepts_a_correct_russian_phrase(context, make_record) -> None:
    context.services.language_tool = CapturingLanguageTool()
    analyzer = SpellingAnalyzer(AnalyzerConfig(options={"use_hunspell": False}))

    issues = list(analyzer.analyze(make_record("Hello.", "Привет, как дела?"), context))

    assert issues == []


def test_spelling_ignores_multitoken_game_names_from_merged_dictionaries(
    context, make_record
) -> None:
    text = "Сота Сил пришёл домой."
    start = text.index("Сота Сил")
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="TYPOS",
                rule_id="MORFOLOGIK_RULE_RU_RU",
                message="Неизвестное слово",
                offset=start,
                error_length=len("Сота Сил"),
                replacements=[],
            )
        ]
    )
    analyzer = SpellingAnalyzer(AnalyzerConfig(options={"use_hunspell": False}))

    assert list(analyzer.analyze(make_record("Sotha Sil", text), context)) == []


def test_grammar_analyzer_ignores_known_game_name_only_match(context, make_record) -> None:
    text = "Неревар"
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="GRAMMAR",
                rule_id="TestNameRule",
                message="Проверьте имя",
                offset=0,
                error_length=len(text),
                replacements=["Неревар"],
            )
        ]
    )

    assert list(GrammarAnalyzer().analyze(make_record("Nerevar", text), context)) == []


def test_grammar_analyzer_ignores_game_id_match(context, make_record) -> None:
    text = "NPC_001"
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="GRAMMAR",
                rule_id="TestIdRule",
                message="Проверьте ID",
                offset=0,
                error_length=len(text),
                replacements=[],
            )
        ]
    )

    assert list(GrammarAnalyzer().analyze(make_record("NPC_001", text), context)) == []


def test_grammar_analyzer_applies_scoped_profile_exceptions(context, make_record) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.exceptions.entries = [
        ExceptionEntry(pattern=r"особое имя", scope="grammar", note="Game term")
    ]
    context.dictionaries = DictionaryManager(context.profile)
    text = "особое имя"
    context.services.language_tool = CapturingLanguageTool(
        [
            SimpleNamespace(
                category="GRAMMAR",
                rule_id="TestRule",
                message="Test",
                offset=0,
                error_length=len(text),
                replacements=[],
            )
        ]
    )

    assert list(GrammarAnalyzer().analyze(make_record("Name", text), context)) == []


def test_morphology_does_not_join_words_across_profile_variable(context, make_record) -> None:
    context.profile.rules.placeholder_patterns.append(r"@[^@]+@")
    record = make_record("To the house.", "К @дом@.")

    issues = list(MorphologyAnalyzer().analyze(record, context))

    assert issues == []
