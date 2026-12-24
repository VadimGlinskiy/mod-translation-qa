from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExceptionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: str
    scope: str = "all"
    note: str = ""

    @field_validator("pattern")
    @classmethod
    def _valid_pattern(cls, pattern: str) -> str:
        if not pattern:
            raise ValueError("exception pattern must not be empty")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"invalid exception regex {pattern!r}: {exc}") from exc
        return pattern


class ExceptionsData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[ExceptionEntry] = Field(default_factory=list)
    allowed_words: list[str] = Field(default_factory=list)
    style_cliches: list[str] = Field(default_factory=list)
