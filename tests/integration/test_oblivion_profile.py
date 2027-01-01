from __future__ import annotations

import json
from pathlib import Path

from mod_translation_qa.analyzers.game_rules import GameRulesAnalyzer
from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.profiles.loader import load_profile


def test_oblivion_profile_rules_on_isolated_eet_cases(context, make_record) -> None:
    fixture_path = Path(__file__).parents[1] / "fixtures" / "oblivion_profile_cases.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    profile = load_profile(fixture["profile"])

    assert profile.rules.charset == "cp1251"
    assert profile.rules.forbidden_glyphs == "ёЁ«»—–…“”‘’"
    assert profile.classify(make_record("", "", grup="BOOK", champ="DESC")).value == "book_text"
    assert profile.classify(make_record("", "", grup="INFO", champ="NAM1")).value == "dialogue"
    # Oblivion SCDA rows can contain user-facing localized strings. The source
    # script text lives in SCTX and remains protected as script code.
    assert profile.classify(make_record("", "", grup="SCPT", champ="SCDA")).value == "entity"
    assert profile.rules.book_dropcap_assets["А"] == "Book_rus/fancy_font/r_01.dds"

    context.profile = profile
    issues_by_case = {}
    for case in fixture["cases"]:
        record = make_record(
            case["original"],
            case["translation"],
            grup=case["grup"],
            champ=case["champ"],
            edid=case["edid"],
        )
        issues_by_case[case["name"]] = {
            issue.rule_id for issue in TechnicalAnalyzer().analyze(record, context)
        }

    for case in fixture["cases"]:
        assert issues_by_case[case["name"]] == set(case["issues"])


def test_oblivion_glyph_and_cp1251_rules_are_loaded(context, make_record) -> None:
    context.profile = load_profile("oblivion")
    record = make_record("A short line.", "Ёж… 😀", grup="BOOK", champ="DESC")

    issues = list(TechnicalAnalyzer().analyze(record, context))

    assert [issue.original_fragment for issue in issues if issue.rule_id == "forbidden_glyph"] == ["Ё", "…"]
    assert [issue.original_fragment for issue in issues if issue.rule_id == "charset_error"] == ["😀"]


def test_oblivion_player_address_rule_only_checks_dialogue_fields(context, make_record) -> None:
    context.profile = load_profile("oblivion")
    dialogue = make_record("Are you ready?", "Вы готовы?", grup="INFO", champ="NAM1")
    script_message = make_record("Are you ready?", "Вы готовы?", grup="SCPT", champ="SCDA")

    dialogue_issues = list(GameRulesAnalyzer().analyze(dialogue, context))
    script_issues = list(GameRulesAnalyzer().analyze(script_message, context))

    assert [issue.rule_id for issue in dialogue_issues] == ["formal_player_address"]
    assert script_issues == []
