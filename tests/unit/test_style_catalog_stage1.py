from __future__ import annotations

import json
from pathlib import Path

from mod_translation_qa.dictionaries.style_catalog import (
    KNOWN_GAMES,
    SettingMode,
    StyleCatalog,
    StyleCatalogEntry,
    load_style_catalog,
    validate_style_catalog,
)


def test_qa_e01_catalog_loads_with_30_valid_entries() -> None:
    catalog = load_style_catalog()
    assert len(catalog.entries) >= 30
    assert validate_style_catalog(catalog) == []
    categories = {e.category for e in catalog.entries}
    assert {"anachronism", "modern_slang", "bureaucratic", "calque"}.issubset(categories)


def test_qa_e01_validator_rejects_duplicates_and_unknown_games() -> None:
    sample = load_style_catalog().entries[0]
    bad = sample.model_copy(update={"games": ["unknown_game"]})
    dup = StyleCatalog(entries=[sample, sample, bad])
    errs = validate_style_catalog(dup)
    assert any("Duplicate" in e for e in errs)
    assert any("unknown game" in e for e in errs)


def test_qa_e02_six_profiles_and_setting_modes() -> None:
    catalog = load_style_catalog()
    train = next(e for e in catalog.entries if e.id == "anach_train_ahead")
    for game in ("morrowind", "oblivion", "skyrim"):
        assert catalog.applies_to(train, game=game, record_kind="dialogue")
        assert not catalog.applies_to(train, game=game, record_kind="script")
        assert not catalog.applies_to(train, game=game, record_kind="header")
        assert not catalog.applies_to(train, game=game, record_kind="dialogue", setting_mode=SettingMode.PARODY)
        assert not catalog.applies_to(train, game=game, record_kind="dialogue", setting_mode=SettingMode.MODERN_SETTING)
    for game in ("fallout3", "vegas", "fallout4"):
        assert not catalog.applies_to(train, game=game, record_kind="dialogue")


def test_qa_e13_frozen_golden_dataset_valid() -> None:
    path = Path("tests/regression/style_review_stage1_golden.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["status"] == "frozen_before_tuning"
    cases = data["cases"]
    assert len(cases) >= 10
    for case in cases:
        assert case["game"] in KNOWN_GAMES
        assert case["expected"] in {"inappropriate", "appropriate", "insufficient_context"}
