"""Tests for BDD lore-term substring verification across all 6 games."""
from __future__ import annotations

from mod_translation_qa.analyzers.base import AnalyzerContext
from mod_translation_qa.analyzers.terminology import TerminologyAnalyzer
from mod_translation_qa.context.models import ReferencePair
from mod_translation_qa.core.models import EetRecord, RecordIdentity, RecordKind, Severity
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.profiles.loader import load_profile


def _rec(original: str, translation: str, grup: str = "INFO", champ: str = "NAM1") -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup=grup, form_id="0001", edid="TestRec", champ=champ, index="0"),
        original=original,
        translation=translation,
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
        trad_content_start=None,
        trad_content_end=None,
        trad_self_closing=True,
        kind=RecordKind.DIALOGUE,
    )


def _ctx(pairs: list[ReferencePair]) -> AnalyzerContext:
    profile = load_profile("fallout4")
    dictionaries = DictionaryManager(profile=profile)
    # Attach reference pairs directly using the same index builder used in production.
    for pair in pairs:
        key = (pair.group.casefold(), pair.champ.casefold(), pair.original.casefold())
        dictionaries._reference_pairs.setdefault(key, []).append(pair)
    dictionaries._bdd_lore_index = dictionaries._build_bdd_lore_index(pairs)
    return AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        services=None,
        config={},
        stats={},
    )


def _bdd(group: str, champ: str, original: str, translation: str, *, confirmed: bool = True) -> ReferencePair:
    return ReferencePair(
        group=group,
        champ=champ,
        original=original,
        translation=translation,
        source_kind="bdd",
        origin="bdd.sqlite",
        priority="bdd",
        count=1,
        confirmed=confirmed,
    )


def test_bdd_lore_term_flags_wrong_translation_in_dialogue() -> None:
    ctx = _ctx([
        _bdd("FACT", "FULL", "Brotherhood of Steel", "Братство Стали"),
        _bdd("NPC_", "FULL", "Brotherhood of Steel Proctor", "Проктор Братства Стали"),
        _bdd("KEYM", "FULL", "Key", "Ключ"),
        _bdd("FACT", "FULL", "Raiders", "Рейдеры", confirmed=False),
    ])
    analyzer = TerminologyAnalyzer()

    issues = list(analyzer.analyze(_rec(
        "I joined the Brotherhood of Steel yesterday and lost my Key.",
        "Я вчера вступил в Братство Железа и потерял свой предмет.",
    ), ctx))
    lore = [i for i in issues if i.rule_id == "bdd_lore_term_mismatch"]
    assert len(lore) == 1
    assert lore[0].original_fragment == "Brotherhood of Steel"
    assert lore[0].suggestion == "Братство Стали"
    assert lore[0].severity == Severity.INFO
    assert lore[0].source == "bdd:FACT.FULL"


def test_bdd_lore_term_accepts_inflected_russian_form() -> None:
    ctx = _ctx([_bdd("FACT", "FULL", "Brotherhood of Steel", "Братство Стали")])
    analyzer = TerminologyAnalyzer()
    issues = list(analyzer.analyze(_rec(
        "We work for the Brotherhood of Steel.",
        "Мы работаем на Братство Стали.",
    ), ctx))
    assert not [i for i in issues if i.rule_id == "bdd_lore_term_mismatch"]


def test_bdd_lore_term_accepts_inflected_rare_toponym() -> None:
    ctx = _ctx([_bdd("LCTN", "FULL", "Eastmarch", "Истмарк")])
    analyzer = TerminologyAnalyzer()
    issues = list(analyzer.analyze(_rec(
        "The sulfur pools of Eastmarch are lovely!",
        "Серные бассейны Истмарка прекрасны!",
    ), ctx))
    assert not [i for i in issues if i.rule_id == "bdd_lore_term_mismatch"]


def test_bdd_lore_term_accepts_soft_sign_adjective_inflection() -> None:
    ctx = _ctx([_bdd("LCTN", "FULL", "Raven Rock", "Воронья Скала")])
    analyzer = TerminologyAnalyzer()
    issues = list(analyzer.analyze(_rec(
        "I imagine the ash spawn attacks on Raven Rock will cease now.",
        "Думаю, теперь атаки порождений пепла на Воронью Скалу прекратятся.",
    ), ctx))
    assert not [i for i in issues if i.rule_id == "bdd_lore_term_mismatch"]


def test_bdd_lore_term_longest_match_and_no_exact_duplicate() -> None:
    ctx = _ctx([
        _bdd("FACT", "FULL", "Brotherhood of Steel", "Братство Стали"),
        _bdd("NPC_", "FULL", "Brotherhood of Steel Proctor", "Проктор Братства Стали"),
    ])
    analyzer = TerminologyAnalyzer()

    # Exact full-string match is handled by bdd_translation_hint, not duplicated here.
    exact = list(analyzer.analyze(_rec(
        "Brotherhood of Steel",
        "Братство Железа",
        grup="FACT",
        champ="FULL",
    ), ctx))
    assert not [i for i in exact if i.rule_id == "bdd_lore_term_mismatch"]

    # Overlapping longer match suppresses shorter nested match.
    nested = list(analyzer.analyze(_rec(
        "Meet the Brotherhood of Steel Proctor there.",
        "Встреть там офицера.",
    ), ctx))
    lore = [i for i in nested if i.rule_id == "bdd_lore_term_mismatch"]
    assert len(lore) == 1
    assert lore[0].original_fragment == "Brotherhood of Steel Proctor"
