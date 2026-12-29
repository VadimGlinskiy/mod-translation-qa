from __future__ import annotations

from dataclasses import dataclass

from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
from mod_translation_qa.analyzers.grammar import GrammarAnalyzer
from mod_translation_qa.analyzers.morphology import MorphologyAnalyzer
from mod_translation_qa.analyzers.spelling import SpellingAnalyzer
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import EetRecord, RecordIdentity, RecordKind
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.profiles.loader import load_profile


@dataclass
class _FakeLTMatch:
    category: str
    rule_id: str
    offset: int
    error_length: int
    message: str
    replacements: list[str]


class _FakeLanguageTool:
    def __init__(self, matches: list[_FakeLTMatch]) -> None:
        self._matches = matches

    def check(self, _text: str) -> list[_FakeLTMatch]:
        return list(self._matches)


class _FakeHunspell:
    available = False

    def lookup(self, _word: str) -> bool:
        return False

    def suggest(self, _word: str, _limit: int = 3) -> list[str]:
        return []


class _FakeServices:
    def __init__(self, matches: list[_FakeLTMatch]) -> None:
        self.language_tool = _FakeLanguageTool(matches)
        self.hunspell = _FakeHunspell()


def _make_record(
    text: str,
    orig: str = "Test line.",
    *,
    grup: str = "INFO",
    champ: str = "NAM1",
    edid: str = "TestTopic",
    form_id: str = "01000001",
    index: str = "0",
    kind: RecordKind = RecordKind.DIALOGUE,
) -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(
            grup=grup,
            form_id=form_id,
            edid=edid,
            champ=champ,
            index=index,
        ),
        original=orig,
        translation=text,
        status="50",
        comment="",
        idstexte="",
        icon="",
        perso="",
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
        kind=kind,
    )


def _make_context(matches: list[_FakeLTMatch] | None = None) -> AnalyzerContext:
    profile = load_profile("oblivion")
    dictionaries = DictionaryManager(profile)
    return AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        services=_FakeServices(matches or []),  # type: ignore[arg-type]
        config=QaConfig(language_tool=True),
        stats=RunStats(),
    )


def test_spelling_skips_inflected_lore_words_and_yo_only_lt_suggestions() -> None:
    text = "В Бравиле и Сиродиле найдется работа."
    matches = [
        _FakeLTMatch("TYPOS", "MORFOLOGIK_RULE_RU_RU", 2, 7, "Орфография", ["Правиле"]),
        _FakeLTMatch("TYPOS", "MORFOLOGIK_RULE_RU_RU", 12, 8, "Орфография", ["Сиро диле"]),
        _FakeLTMatch("TYPOS", "MORFOLOGIK_RULE_RU_RU", 21, 8, "Орфография", ["найдётся"]),
    ]
    ctx = _make_context(matches)
    issues = list(SpellingAnalyzer().analyze(_make_record(text), ctx))
    assert issues == []


def test_grammar_skips_lt_suggestions_introducing_forbidden_glyphs_and_lore_numerals() -> None:
    text = "В коробках, - один септим."
    matches = [
        _FakeLTMatch("PUNCTUATION", "COMMA_DEFIS", 10, 3, "После запятой должно стоять тире", [", —"]),
        _FakeLTMatch("GRAMMAR", "SKLONENIJE_NUM_NN", 14, 11, "Числительное не согласуется", ["один септима"]),
    ]
    ctx = _make_context(matches)
    issues = list(GrammarAnalyzer().analyze(_make_record(text), ctx))
    assert issues == []


def test_morphology_skips_lore_noun_septim_and_adverbial_vokrug() -> None:
    text = "Не можешь подать даже один септим, а вокруг одни зануды!"
    ctx = _make_context()
    issues = list(MorphologyAnalyzer().analyze(_make_record(text), ctx))
    assert issues == []


def test_morphology_respects_comma_barrier_sentence_offsets_and_kotoryi() -> None:
    text = (
        "Диана подтвердила, что дом готов. Кроме того, Диана дала заклинание. "
        "Нужно подбодрить мужчину, который днями пьет на улицах."
    )
    ctx = _make_context()
    issues = list(MorphologyAnalyzer().analyze(_make_record(text), ctx))
    assert issues == []


def test_document_proper_names_harvested_for_spelling() -> None:
    profile = load_profile("oblivion")
    dictionaries = DictionaryManager(profile)
    npc_rec = _make_record("Читара", orig="Cheetara", grup="NPC_", champ="FULL", edid="Cheetara", form_id="01000001", index="1", kind=RecordKind.ENTITY)
    dictionaries.add_document_proper_names([npc_rec])
    ctx = AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        services=_FakeServices([
            _FakeLTMatch("TYPOS", "MORFOLOGIK_RULE_RU_RU", 6, 6, "Орфография", ["Гитары"]),
        ]),  # type: ignore[arg-type]
        config=QaConfig(language_tool=True),
        stats=RunStats(),
    )
    issues = list(SpellingAnalyzer().analyze(_make_record("Посох Читары"), ctx))
    assert issues == []


def test_semantic_skips_unstoppable_and_concessive_by_ni() -> None:
    from mod_translation_qa.analyzers.semantic import SemanticAnalyzer

    ctx = _make_context()
    r1 = _make_record("Его будет уже не остановить.", orig="He'll become unstoppable.")
    r2 = _make_record("Когда бы мы ни понадобились, зови.", orig="Shall you ever need us, call.")
    issues = list(SemanticAnalyzer().analyze(r1, ctx)) + list(SemanticAnalyzer().analyze(r2, ctx))
    assert [i for i in issues if i.rule_id == "negation_added"] == []
