from __future__ import annotations

import re

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mod_translation_qa.core.source_priority import SourcePriority


class TerminologyEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    gender: Literal["masc", "femn", "neut", ""] = ""
    animacy: Literal["anim", "inan", ""] = ""
    indeclinable: bool = False
    forms: dict[str, str] = Field(default_factory=dict)
    variants: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    match_forms: bool = True
    case_sensitive: bool = False
    groups: list[str] = Field(default_factory=list)
    champs: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)
    origin: str = "profile"
    priority: SourcePriority = "profile"
    note: str = ""

    @field_validator("source", "target")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("terminology source/target must not be empty")
        return value

    @model_validator(mode="after")
    def _validate_forms(self) -> "TerminologyEntry":
        cases = {"nomn", "gent", "datv", "accs", "ablt", "loct"}
        unknown = set(self.forms) - cases
        if unknown:
            raise ValueError(f"unknown case keys for {self.target}: {sorted(unknown)}")
        if self.forms and "nomn" not in self.forms:
            self.forms["nomn"] = self.target
        if self.indeclinable and self.forms:
            self.forms = {case: self.target for case in self.forms}
        return self

    @property
    def canonical(self) -> str:
        return self.target

    @field_validator("exclude_patterns")
    @classmethod
    def _valid_exclude_patterns(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid terminology exclude regex {pattern!r}: {exc}") from exc
        return patterns

    def applies_to(self, grup: str, champ: str) -> bool:
        if self.groups and grup not in self.groups:
            return False
        if self.champs and champ not in self.champs:
            return False
        return True

    def all_targets(self) -> list[str]:
        return list(dict.fromkeys([self.target, *self.forms.values(), *self.variants]))


class TerminologyData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms: list[TerminologyEntry] = Field(default_factory=list)
