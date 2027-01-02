from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.analyzers.profanity import contains_explicit_profanity
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.registry import build_analyzers
from mod_translation_qa.dictionaries.exceptions import ExceptionEntry
from mod_translation_qa.profiles.loader import load_profile


@pytest.mark.parametrize(
    "text",
    [
        "Блядь, что это?",
        "Они заебались ждать.",
        "Это пиздец.",
        "Сука, опять заперто.",
        "Эти суки всё испортили.",
        "Пидарас, опять заперто.",
        "Какой же гандон.",
        "Убери эту залупу.",
        "Ёб твою мать.",
        "Уёбок конченый.",
        "Хватит выёбываться!",
        "Не заебывай меня.",
        "Недоёб.",
        "Разъёб полный.",
        "Он переебал его дубиной.",
        "Он вьебал по столу.",
        "Сьебались отсюда!",
        "Поебень какая-то.",
        "Сучий потрох.",
        "Сучья работа.",
        "xуй",
        "п*здец",
        "бл*дь",
        "х*й",
        "пздц",
        "х у й",
        "x u i",
        "eblan",
        "ebanat",
        "suka",
        "gandon",
        "b.l.y.a.t",
        "p1zdets",
    ],
)
def test_detects_explicit_forms_and_common_masking(text: str) -> None:
    assert contains_explicit_profanity(text)


@pytest.mark.parametrize(
    "text",
    [
        "Останься себе на уме.",
        "Ребёнок колебался у двери.",
        "Не перебарщивай с выражениями.",
        "Около корабля стоял торговец.",
        "На поясе висела старая сабля.",
        "Цена — три рубля.",
        "Употреблять зелье.",
        "Здесь водятся барсуки и шкура барсука.",
        "На дереве виднелся сучок.",
        "Архимаг изучает алхимию, хитин и схему.",
        "Хер с ним, химия и хипстерская музыка.",
        "Чёрт побери, мерзавец и сволочь.",
        "Это очень плохо.",
        "Имя NPC: Asuka.",
        "Debate club.",
        "Нельзя отрицать тихую и плохую погоду.",
        "Товарищи подстрахуют нас на входе.",
        "<IMG alt=\"pizd\">Дорожный знак</IMG>",
    ],
)
def test_ignores_neutral_words_and_non_obscene_substitutions(text: str) -> None:
    assert not contains_explicit_profanity(text)


def test_modqa_blocks_translation_but_does_not_scan_original_or_obey_module_filter(tmp_path: Path) -> None:
    xml = tmp_path / "sample.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DocumentElement>"
        "<ESP><GRUP>INFO</GRUP><ID>1</ID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX>"
        "<ORIGINAL>What the fuck happened?</ORIGINAL><TRADUIT>Чёрт побери, что произошло?</TRADUIT></ESP>"
        "<ESP><GRUP>INFO</GRUP><ID>2</ID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX>"
        "<ORIGINAL>A neutral line.</ORIGINAL><TRADUIT>Блядь, всё сломалось.</TRADUIT></ESP>"
        "</DocumentElement>",
        encoding="utf-8",
    )

    result = QAEngine("oblivion").check_file(xml, analyzers={"technical"}, progress=False)

    issues = [issue for issue in result.issues if issue.rule_id == "explicit_profanity"]
    assert len(issues) == 1
    assert issues[0].record_id.startswith("INFO:2:")
    assert issues[0].blocking is True
    assert issues[0].suggestion is None


@pytest.mark.parametrize("game", ["fallout4", "fallout3", "vegas", "skyrim", "oblivion", "morrowind"])
def test_required_for_all_game_profiles_even_when_analyzer_filter_omits_it(game: str) -> None:
    analyzers = build_analyzers(load_profile(game), selected={"technical"})
    assert "profanity" in analyzers


def test_profile_exceptions_cannot_suppress_explicit_profanity(tmp_path: Path) -> None:
    xml = tmp_path / "sample.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DocumentElement><ESP><GRUP>INFO</GRUP><ID>1</ID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX>"
        "<ORIGINAL>Line</ORIGINAL><TRADUIT>Пиздец.</TRADUIT></ESP></DocumentElement>",
        encoding="utf-8",
    )
    profile = load_profile("oblivion")
    profile.exceptions.entries = [ExceptionEntry(pattern=".*", scope="all")]

    result = QAEngine(profile).check_file(xml, analyzers={"profanity"}, progress=False)

    assert [issue.rule_id for issue in result.issues] == ["explicit_profanity"]
