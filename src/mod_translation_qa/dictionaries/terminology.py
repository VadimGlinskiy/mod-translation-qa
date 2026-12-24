from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class TerminologyEntry(BaseModel):
    source: str
    target: str
    variants: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    match_forms: bool = True
    case_sensitive: bool = False
    groups: list[str] = Field(default_factory=list)
    champs: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)
    origin: str = "profile"
    note: str = ""

    @field_validator("source", "target")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("terminology source/target must not be empty")
        return value

    def applies_to(self, grup: str, champ: str) -> bool:
        if self.groups and grup not in self.groups:
            return False
        if self.champs and champ not in self.champs:
            return False
        return True

    def all_targets(self) -> list[str]:
        return [self.target, *self.variants]


class TerminologyData(BaseModel):
    terms: list[TerminologyEntry] = Field(default_factory=list)
