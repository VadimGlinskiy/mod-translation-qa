from __future__ import annotations

from pydantic import BaseModel, Field


class ExceptionEntry(BaseModel):
    pattern: str
    scope: str = "all"
    note: str = ""


class ExceptionsData(BaseModel):
    entries: list[ExceptionEntry] = Field(default_factory=list)
    allowed_words: list[str] = Field(default_factory=list)
    style_cliches: list[str] = Field(default_factory=list)
