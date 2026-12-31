"""Unit tests for QA-LING-01..06 and QA-LING-09 deterministic checks."""
from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.analyzers.ling_checks import (
    apply_project_dict_exclusions,
    check_actor_swap_hint,
    check_kinship_mismatch,
    check_npc_register_switch,
    check_spatial_mismatch,
    check_stat_mismatch,
    check_time_mismatch,
)


def test_qa_ling_01_spatial() -> None:
    assert check_spatial_mismatch("North Gate", "Южные ворота")
    assert check_spatial_mismatch("behind the church", "перед церковью")
    assert not check_spatial_mismatch("You are right.", "Ты прав.")
    assert not check_spatial_mismatch("North Gate", "Северные ворота")


def test_qa_ling_02_time() -> None:
    assert check_time_mismatch("before midnight", "после полуночи")
    assert not check_time_mismatch("60 minutes", "час")


def test_qa_ling_03_kinship() -> None:
    assert check_kinship_mismatch("his brother", "его сестра")
    assert check_kinship_mismatch("my daughter", "мой сын")
    assert not check_kinship_mismatch("Brotherhood of Steel", "Братство Стали")


def test_qa_ling_04_stat() -> None:
    assert check_stat_mismatch("Increases damage by 15%", "Увеличивает сопротивление урону на 15%")
    assert not check_stat_mismatch("Increases damage resistance by 15%", "Увеличивает сопротивление урону на 15%")


def test_qa_ling_05_actor_swap() -> None:
    assert check_actor_swap_hint("He killed her.", "Она убила его.")
    assert not check_actor_swap_hint("He killed her.", "Она была убита им.")


def test_qa_ling_06_register_switch() -> None:
    findings = check_npc_register_switch([
        {"speaker": "NPC_1", "addressee": "Player", "trad": "Ты готов?"},
        {"speaker": "NPC_1", "addressee": "Player", "trad": "Вы готовы?"},
    ])
    assert len(findings) == 1


def test_qa_ling_09_project_dict_exclusion_scoped() -> None:
    issues = [
        {"analyzer": "spelling", "original_fragment": "Кселзаз"},
        {"analyzer": "spelling", "original_fragment": "превед"},
    ]
    out = apply_project_dict_exclusions(issues, {"Кселзаз"})
    assert [x["original_fragment"] for x in out] == ["превед"]
