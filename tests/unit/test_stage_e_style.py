from __future__ import annotations

from mod_translation_qa.analyzers.style_appropriateness import check_style_appropriateness
from mod_translation_qa.core.models import RecordKind


def test_fantasy_catches_train_anachronism_but_fallout_allows_it() -> None:
    hits_tes = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original="Don't get ahead of yourself.",
        translation="Не беги впереди паровоза.",
    )
    assert any(h.rule_id == "anachronism_hint" for h in hits_tes)

    hits_fo4 = check_style_appropriateness(
        profile_id="fallout4",
        kind=RecordKind.DIALOGUE,
        original="Don't get ahead of yourself.",
        translation="Не беги впереди паровоза.",
    )
    assert not any(h.rule_id == "anachronism_hint" for h in hits_fo4)


def test_original_excuses_anachronism() -> None:
    hits = check_style_appropriateness(
        profile_id="skyrim",
        kind=RecordKind.DIALOGUE,
        original="The steam engine is loud.",
        translation="Этот паровоз шумит.",
    )
    assert not any(h.rule_id == "anachronism_hint" for h in hits)


def test_modern_slang_and_calques_detected_in_both_eras() -> None:
    for game in ("morrowind", "fallout4"):
        slang = check_style_appropriateness(
            profile_id=game,
            kind=RecordKind.DIALOGUE,
            original="That's weird.",
            translation="Это полный кринж.",
        )
        assert any(h.rule_id == "modern_slang_hint" for h in slang)

    calque = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original="That makes sense.",
        translation="Это делает смысл.",
    )
    assert any(h.rule_id == "calque_hint" for h in calque)


def test_bureaucratic_only_in_dialogue() -> None:
    dlg = check_style_appropriateness(
        profile_id="fallout4",
        kind=RecordKind.DIALOGUE,
        original="We leave to survive.",
        translation="В целях выживания мы уходим.",
    )
    assert any(h.rule_id == "contextual_register_hint" for h in dlg)

    book = check_style_appropriateness(
        profile_id="fallout4",
        kind=RecordKind.BOOK_TEXT,
        original="For survival purposes.",
        translation="В целях выживания.",
    )
    assert not any(h.rule_id == "contextual_register_hint" for h in book)
