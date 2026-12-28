from __future__ import annotations

from pathlib import Path

from mod_translation_qa.analyzers.style_appropriateness import (
    assess_original_image,
    check_style_appropriateness,
)
from mod_translation_qa.core.models import RecordKind
from mod_translation_qa.dictionaries.style_catalog import SettingMode, load_style_catalog
from mod_translation_qa.storage.decisions import DecisionStore


def test_qa_e03_tags_masked_and_exact_span_preserved() -> None:
    text = "Не беги <br> впереди паровоза."
    hits = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original="Don't rush ahead.",
        translation=text,
    )
    assert len(hits) == 1
    assert text[hits[0].start : hits[0].end] == "впереди паровоза"


def test_qa_e04_original_image_assessment() -> None:
    cat = load_style_catalog()
    train = next(e for e in cat.entries if e.id == "anach_train_ahead")
    assert assess_original_image(train, "Stay ahead of the locomotive.") == "image_present"
    assert assess_original_image(train, "Don't get ahead of yourself.") == "possibly_introduced"
    assert assess_original_image(train, "") == "unclear"


def test_qa_e10_scoped_decision_hides_only_targeted_record(tmp_path: Path) -> None:
    store = DecisionStore(tmp_path / "decisions.json")
    text = "Не беги впереди паровоза."
    orig = "Don't get ahead of yourself."
    store.record(
        mod_scope="mod1",
        record_uid="rec_book_joke",
        rule_id="anachronism_hint",
        rule_version="1.0.0",
        translation_text=text,
        original_text=orig,
        scope="record",
        verdict="acceptable_variant",
        reason="intentional joke in this book",
    )

    # Suppressed on the joke book record
    suppressed = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original=orig,
        translation=text,
        decision_store=store,
        mod_scope="mod1",
        record_uid="rec_book_joke",
    )
    assert suppressed == []

    # Still reported on a different NPC record
    other = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original=orig,
        translation=text,
        decision_store=store,
        mod_scope="mod1",
        record_uid="rec_npc_other",
    )
    assert len(other) == 1


def test_qa_e02_parody_mode_disables_anachronisms() -> None:
    hits = check_style_appropriateness(
        profile_id="skyrim",
        kind=RecordKind.DIALOGUE,
        original="Don't get ahead of yourself.",
        translation="Не беги впереди паровоза.",
        setting_mode=SettingMode.PARODY,
    )
    assert hits == []


def test_qa_e03_multiple_occurrences_and_no_standalone_false_positive() -> None:
    text = "Не беги впереди паровоза. И ты снова бежишь впереди паровоза!"
    hits = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original="Slow down. Really slow down!",
        translation=text,
    )
    assert len(hits) == 2

    # Standalone 'паровоз' must not fire anach_train_ahead
    single = check_style_appropriateness(
        profile_id="oblivion",
        kind=RecordKind.DIALOGUE,
        original="A strange machine.",
        translation="Это большой паровоз.",
    )
    assert not any(h.pattern_id == "anach_train_ahead" for h in single)
