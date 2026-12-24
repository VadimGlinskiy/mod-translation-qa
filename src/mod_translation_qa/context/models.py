from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from mod_translation_qa.core.source_priority import PRIORITY_ORDER, SourcePriority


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
    indeclinable: bool = False
    forms: dict[str, str] = Field(default_factory=dict)
    allowed_variants: list[str] = Field(default_factory=list)
    notes: str = ""
    origin: str = ""
    priority: SourcePriority = "project"
    groups: list[str] = Field(default_factory=list)
    champs: list[str] = Field(default_factory=list)


class PlotFact(BaseModel):
    subject: str
    fact: str
    origin: str = ""
    confidence: float = 0.6
    attributes: dict[str, str] = Field(default_factory=dict)


class ReferencePair(BaseModel):
    group: str
    champ: str
    original: str
    translation: str
    source_kind: str
    origin: str
    priority: SourcePriority
    count: int = 1
    confirmed: bool = False


class SourceConflict(BaseModel):
    source: str
    value_a: str
    origin_a: str
    value_b: str
    origin_b: str
    message: str
    priority_a: SourcePriority = "profile"
    priority_b: SourcePriority = "profile"


class ProjectContext(BaseModel):
    files: list[ContextFile] = Field(default_factory=list)
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    plot_facts: list[PlotFact] = Field(default_factory=list)
    style_notes: list[str] = Field(default_factory=list)
    reference_pairs: list[ReferencePair] = Field(default_factory=list)
    conflicts: list[SourceConflict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def evidence(self) -> list[str]:
        return sorted({f.file_name for f in self.files})
