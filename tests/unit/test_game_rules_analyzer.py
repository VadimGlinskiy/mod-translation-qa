from __future__ import annotations

from mod_translation_qa.analyzers.game_rules import GameRulesAnalyzer
from mod_translation_qa.core.models import RecordKind


def test_player_address_rule_is_scoped_to_configured_game_fields(context, make_record) -> None:
    context.profile.rules.player_address_fields = ["INFO.NAME"]
    context.profile.rules.informal_address = "ты"
    context.profile.meta.name = "Test game profile"

    configured = make_record("Speak to the player.", "Вы готовы?", grup="INFO", champ="NAME")
    unrelated = make_record("Book text.", "Вы готовы?", grup="BOOK", champ="TEXT")

    issues = list(GameRulesAnalyzer().analyze(configured, context))

    assert [issue.rule_id for issue in issues] == ["formal_player_address"]
    assert "Test game profile" in issues[0].message
    assert "ты" in issues[0].message
    assert list(GameRulesAnalyzer().analyze(unrelated, context)) == []
