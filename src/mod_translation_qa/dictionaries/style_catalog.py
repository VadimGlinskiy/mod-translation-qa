"""Validated YAML/Pydantic catalog for QA-E style appropriateness rules (QA-E01, QA-E02)."""
from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

KNOWN_GAMES = frozenset({"morrowind", "oblivion", "skyrim", "fallout3", "vegas", "fallout4"})
UNIVERSE_BY_GAME: dict[str, str] = {
    "morrowind": "tes",
    "oblivion": "tes",
    "skyrim": "tes",
    "fallout3": "fallout",
    "vegas": "fallout",
    "fallout4": "fallout",
}


class SettingMode(StrEnum):
    NORMAL = "normal"
    PARODY = "parody"
    MODERN_SETTING = "modern_setting"


class StyleExample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original: str
    translation: str
    game: str
    record_kind: str = "dialogue"
    expected: Literal["inappropriate", "appropriate", "insufficient_context"]
    setting_mode: SettingMode = SettingMode.NORMAL
    note: str = ""


class StyleCatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=3)
    version: str = "1.0.0"
    category: Literal["anachronism", "modern_slang", "bureaucratic", "calque", "modern_idiom"]
    status: Literal["experimental", "pilot", "approved"] = "experimental"
    universes: list[Literal["tes", "fallout"]] = Field(default_factory=lambda: ["tes", "fallout"])
    games: list[str] = Field(default_factory=list)
    record_kinds: list[str] = Field(default_factory=lambda: ["dialogue", "book_text"])
    required_lemmas: list[str] = Field(min_length=1)
    variants: list[str] = Field(default_factory=list)
    pattern: str = Field(min_length=2)
    english_cues: list[str] = Field(default_factory=list)
    exclusion_pattern: str = ""
    explanation: str = Field(min_length=5)
    alternatives: list[str] = Field(default_factory=list)
    source: str = Field(min_length=3)
    examples: list[StyleExample] = Field(min_length=1)

    @field_validator("pattern")
    @classmethod
    def _valid_regex(cls, value: str) -> str:
        re.compile(value)
        return value

    @field_validator("exclusion_pattern")
    @classmethod
    def _valid_excl_regex(cls, value: str) -> str:
        if value:
            re.compile(value)
        return value


class StyleCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    entries: list[StyleCatalogEntry] = Field(default_factory=list)

    def applies_to(
        self,
        entry: StyleCatalogEntry,
        *,
        game: str,
        record_kind: str,
        setting_mode: SettingMode = SettingMode.NORMAL,
    ) -> bool:
        if record_kind in {"header", "script"}:
            return False
        if setting_mode in {SettingMode.PARODY, SettingMode.MODERN_SETTING} and entry.category in {
            "anachronism",
            "modern_slang",
        }:
            return False
        game_cf = game.casefold()
        universe = UNIVERSE_BY_GAME.get(game_cf)
        if universe is None:
            return False
        if entry.games and game_cf not in {g.casefold() for g in entry.games}:
            return False
        if not entry.games and universe not in entry.universes:
            return False
        return record_kind in entry.record_kinds


def validate_style_catalog(catalog: StyleCatalog) -> list[str]:
    """Return human-readable validation errors for duplicate IDs, bad games, or empty fields."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for entry in catalog.entries:
        if entry.id in seen_ids:
            errors.append(f"Duplicate style entry id: {entry.id}")
        seen_ids.add(entry.id)
        for g in entry.games:
            if g.casefold() not in KNOWN_GAMES:
                errors.append(f"{entry.id}: unknown game {g!r}")
        if not entry.pattern.strip():
            errors.append(f"{entry.id}: empty pattern")
        if entry.exclusion_pattern and entry.exclusion_pattern == entry.pattern:
            errors.append(f"{entry.id}: exclusion_pattern matches pattern identically")
        if not entry.examples:
            errors.append(f"{entry.id}: missing examples")
        for ex in entry.examples:
            if ex.game.casefold() not in KNOWN_GAMES:
                errors.append(f"{entry.id}: example uses unknown game {ex.game!r}")
    return errors


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent.parent / "resources" / "style_catalog.yaml"


def load_style_catalog(path: str | Path | None = None) -> StyleCatalog:
    target = Path(path) if path is not None else DEFAULT_CATALOG_PATH
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Style catalog must be a YAML mapping: {target}")
    catalog = StyleCatalog.model_validate(data)
    errors = validate_style_catalog(catalog)
    if errors:
        raise ValueError("Invalid style catalog: " + "; ".join(errors))
    return catalog
