from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mod_translation_qa.core.models import EetRecord, RecordKind
from mod_translation_qa.dictionaries.exceptions import ExceptionsData
from mod_translation_qa.dictionaries.proper_names import ProperNamesData
from mod_translation_qa.dictionaries.terminology import TerminologyData


class ProfileMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    language: str = "ru"
    source_language: str = "en"
    version: str = "1.0.0"
    description: str = ""


class AnalyzerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    options: dict[str, Any] = Field(default_factory=dict)


class GameRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    forbidden_glyphs: str = ""
    glyph_replacements: dict[str, str] = Field(default_factory=dict)
    check_cp1251: bool = True
    charset: str = "cp1251"
    xml_encoding: str = "detect"
    target_charset: str = ""
    dictionary_encoding: str = "utf-8"
    html_tags: list[str] = Field(default_factory=list)
    placeholder_patterns: list[str] = Field(default_factory=list)
    ignore_identifier_tokens_fields: list[str] = Field(default_factory=list)
    control_markers: list[str] = Field(default_factory=list)
    preserve_line_breaks: bool = False
    untranslated_min_words: int = 2
    skip_fields: list[str] = Field(default_factory=list)
    script_fields: list[str] = Field(default_factory=list)
    book_text_fields: list[str] = Field(default_factory=list)
    dialogue_fields: list[str] = Field(default_factory=list)
    ui_fields: list[str] = Field(default_factory=list)
    header_groups: list[str] = Field(default_factory=lambda: ["TES3", "TES4"])
    entity_groups: list[str] = Field(default_factory=list)
    empty_translation_statuses: list[int] = Field(default_factory=lambda: [50, 52, 80, 98, 99])
    empty_translation_exception_edids: list[str] = Field(default_factory=list)
    check_tags_all: bool = False
    player_address_fields: list[str] = Field(default_factory=list)
    formal_address: str = "вы"
    informal_address: str = "ты"
    max_sentence_words: int = 45
    max_chars_by_field: dict[str, int] = Field(default_factory=dict)
    book_dropcap_assets: dict[str, str] = Field(default_factory=dict)

    @field_validator("placeholder_patterns")
    @classmethod
    def _valid_placeholder_patterns(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid placeholder regex {pattern!r}: {exc}") from exc
        return patterns

    @field_validator("max_chars_by_field")
    @classmethod
    def _positive_field_limits(cls, limits: dict[str, int]) -> dict[str, int]:
        invalid = {field: limit for field, limit in limits.items() if limit < 1}
        if invalid:
            raise ValueError(f"field character limits must be positive: {invalid}")
        return limits

    @property
    def effective_target_charset(self) -> str:
        """Encoding used to validate translated text (QA-A05)."""
        return (self.target_charset or self.charset or "utf-8").strip()

    @staticmethod
    def _field(record: EetRecord) -> str:
        return f"{record.identity.grup}.{record.identity.champ}"

    def in_fields(self, record: EetRecord, refs: list[str]) -> bool:
        return self._field(record) in refs


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meta: ProfileMeta
    analyzers: dict[str, AnalyzerConfig] = Field(default_factory=dict)
    rules: GameRules = Field(default_factory=GameRules)
    terminology: TerminologyData = Field(default_factory=TerminologyData)
    proper_names: ProperNamesData = Field(default_factory=ProperNamesData)
    exceptions: ExceptionsData = Field(default_factory=ExceptionsData)
    directory: Path | None = Field(default=None, exclude=True)

    @property
    def version(self) -> str:
        return self.meta.version

    def classify(self, record: EetRecord) -> RecordKind:
        grup, champ = record.identity.grup, record.identity.champ
        field = f"{grup}.{champ}"
        if grup in self.rules.header_groups:
            return RecordKind.HEADER
        if field in self.rules.script_fields or field in self.rules.skip_fields:
            return RecordKind.SCRIPT
        if field in self.rules.book_text_fields:
            return RecordKind.BOOK_TEXT
        if field in self.rules.dialogue_fields:
            return RecordKind.DIALOGUE
        if field in self.rules.ui_fields:
            return RecordKind.UI
        if self.rules.entity_groups and grup in self.rules.entity_groups:
            return RecordKind.ENTITY
        if grup in {"DIAL", "INFO", "QUST"}:
            return RecordKind.DIALOGUE
        if grup in {"BOOK"}:
            return RecordKind.BOOK_TEXT
        if grup in {"GMST", "MESG"}:
            return RecordKind.UI
        return RecordKind.ENTITY

    def analyzer_enabled(self, name: str) -> bool:
        config = self.analyzers.get(name)
        return bool(config and config.enabled)
