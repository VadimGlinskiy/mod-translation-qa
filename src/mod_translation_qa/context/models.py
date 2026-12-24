from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

SourcePriority = Literal["user", "canon", "project", "plot", "profile", "ai", "heuristic"]

PRIORITY_ORDER: dict[str, int] = {
    "user": 0,
    "canon": 1,
    "project": 2,
    "plot": 3,
    "profile": 4,
    "ai": 5,
    "heuristic": 6,
}


class ContextFile(BaseModel):
    path: str
    kind: str
    file_name: str
    size_bytes: int
    modified_at: str
    sha256: str
    mod_binding: str = ""


class GlossaryEntry(BaseModel):
    source: str
    canonical: str
    category: str = ""
    gender: str = ""
    animacy: str = ""
    allowed_variants: list[str] = Field(default_factory=list)
    notes: str = ""
    origin: str = ""
    priority: str = "project"
    groups: list[str] = Field(default_factory=list)


class PlotFact(BaseModel):
    subject: str
    fact: str
    origin: str = ""
    confidence: float = 0.6


class SourceConflict(BaseModel):
    source: str
    value_a: str
    origin_a: str
    value_b: str
    origin_b: str
    message: str


class ProjectContext(BaseModel):
    files: list[ContextFile] = Field(default_factory=list)
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    plot_facts: list[PlotFact] = Field(default_factory=list)
    style_notes: list[str] = Field(default_factory=list)
    conflicts: list[SourceConflict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def evidence(self) -> list[str]:
        return sorted({f.file_name for f in self.files})
