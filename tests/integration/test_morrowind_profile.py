from __future__ import annotations

import json
from pathlib import Path

from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.profiles.loader import load_profile


def test_morrowind_profile_rules_on_isolated_eet_cases(context, make_record) -> None:
    fixture_path = Path(__file__).parents[1] / "fixtures" / "morrowind_profile_cases.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    profile = load_profile(fixture["profile"])

    assert profile.rules.charset == "cp1251"
    assert profile.rules.forbidden_glyphs == "—–…"
    assert profile.rules.html_tags == ["BR", "DIV", "FONT", "IMG", "P"]
    assert profile.classify(make_record("", "", grup="SCPT", champ="SCTX")).value == "script"
    assert profile.classify(make_record("", "", grup="BOOK", champ="TEXT")).value == "book_text"

    context.profile = profile
    issues_by_case = {}
    for case in fixture["cases"]:
        record = make_record(
            case["original"],
            case["translation"],
            grup=case["grup"],
            champ=case["champ"],
        )
        issues_by_case[case["name"]] = {
            issue.rule_id for issue in TechnicalAnalyzer().analyze(record, context)
        }

    for case in fixture["cases"]:
        assert issues_by_case[case["name"]] == set(case["issues"])
