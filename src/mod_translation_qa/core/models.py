from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from mod_translation_qa.context.models import ContextFile, SourceConflict


class Severity(StrEnum):
    CRITICAL = "critical"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class IssueCategory(StrEnum):
    SPELLING = "spelling"
    GRAMMAR = "grammar"
    MORPHOLOGY = "morphology"
    SYNTAX = "syntax"
    TERMINOLOGY = "terminology"
    CONSISTENCY = "consistency"
    STYLE = "style"
    SEMANTIC = "semantic"
    TECHNICAL = "technical"
    GAME_RULES = "game_rules"


class AutofixLevel(StrEnum):
    NONE = "none"
    SAFE = "safe"
    REVIEW = "review"
    AI = "ai"


class QaStatus(StrEnum):
    NOT_CHECKED = "not_checked"
    PASSED = "passed"
    PASSED_WITH_WARNINGS = "passed_with_warnings"
    ISSUES_FOUND = "issues_found"
    REVIEW_REQUIRED = "review_required"
    FAILED = "failed"
    ERROR = "error"


class RecordKind(StrEnum):
    HEADER = "header"
    SCRIPT = "script"
    BOOK_TEXT = "book_text"
    DIALOGUE = "dialogue"
    ENTITY = "entity"
    UI = "ui"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class RecordIdentity:
    grup: str = ""
    form_id: str = ""
    edid: str = ""
    champ: str = ""
    index: str = ""
    occurrence: int = 0
    missing: tuple[str, ...] = ()

    def base_key(self) -> tuple[str, str, str, str, str]:
        return self.grup, self.form_id, self.edid, self.champ, self.index

    def uid_str(self) -> str:
        parts = []
        for name, value in (
            ("GRUP", self.grup),
            ("ID", self.form_id),
            ("EDID", self.edid),
            ("CHAMP", self.champ),
            ("INDEX", self.index),
        ):
            parts.append(quote(value, safe="") if value else f"?{name}")
        uid = "|".join(parts)
        if self.occurrence > 1:
            uid += f"#{self.occurrence}"
        return uid

    def as_str(self) -> str:
        parts = []
        for name, value in (
            ("GRUP", self.grup),
            ("ID", self.form_id),
            ("EDID", self.edid),
            ("CHAMP", self.champ),
            ("INDEX", self.index),
        ):
            parts.append(value if value else f"?{name}")
        key = ":".join(parts)
        if self.missing:
            key += "|partial"
        if self.occurrence > 1:
            key += f"#{self.occurrence}"
        return key

    def locator(self) -> dict[str, str | int]:
        return {
            "record_id": self.as_str(),
            "record_uid": self.uid_str(),
            "GRUP": self.grup,
            "ID": self.form_id,
            "EDID": self.edid,
            "CHAMP": self.champ,
            "INDEX": self.index,
            "occurrence": self.occurrence,
            "partial": bool(self.missing),
        }


@dataclass(slots=True)
class EetRecord:
    ordinal: int
    identity: RecordIdentity
    original: str
    translation: str
    status: str
    comment: str
    idstexte: str
    icon: str
    perso: str
    fields: dict[str, str]
    block_start: int
    block_end: int
    trad_tag_start: int
    trad_tag_end: int
    trad_content_start: int | None
    trad_content_end: int | None
    trad_self_closing: bool
    kind: RecordKind = RecordKind.UNKNOWN

    @property
    def record_id(self) -> str:
        return self.identity.as_str()

    @property
    def record_uid(self) -> str:
        return self.identity.uid_str()

    @property
    def has_translation(self) -> bool:
        return bool(self.translation.strip())

    @property
    def translation_span(self) -> tuple[int, int] | None:
        if self.trad_content_start is None or self.trad_content_end is None:
            return None
        return self.trad_content_start, self.trad_content_end

    def text_hash(self) -> str:
        return hashlib.sha256(self.translation.encode("utf-8")).hexdigest()


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    issue_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    record_id: str
    record_uid: str = ""
    record_ordinal: int = -1
    analyzer: str
    rule_id: str
    severity: Severity
    category: IssueCategory
    message: str
    original_text: str = ""
    translated_text: str = ""
    chunk: str = ""
    original_fragment: str = ""
    suggestion: str | None = None
    fragment_start: int | None = Field(default=None, ge=0)
    fragment_end: int | None = Field(default=None, ge=0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    autofix_level: AutofixLevel = AutofixLevel.NONE
    source: str = ""
    resolved: bool = False
    evidence: list[str] = Field(default_factory=list)
    file_path: str = ""
    context: dict[str, Any] = Field(default_factory=dict)


class IssueSummary(BaseModel):
    total: int = 0
    by_severity: dict[str, int] = Field(default_factory=dict)
    by_category: dict[str, int] = Field(default_factory=dict)
    by_analyzer: dict[str, int] = Field(default_factory=dict)
    autofix_safe: int = 0
    autofix_review: int = 0
    autofix_ai: int = 0
    records_checked: int = 0
    records_with_issues: int = 0


class DocumentInfoModel(BaseModel):
    path: str
    size_bytes: int
    encoding: str
    bom: bool
    newline: str
    record_count: int
    root_tag: str


class QaRunResult(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    engine_version: str
    profile_id: str
    profile_version: str
    file_path: str
    file_sha256: str
    started_at: str
    finished_at: str
    duration_seconds: float
    document: DocumentInfoModel
    status: QaStatus
    score: float = Field(ge=0.0, le=100.0)
    issues: list[Issue] = Field(default_factory=list)
    summary: IssueSummary = Field(default_factory=IssueSummary)
    analyzer_status: dict[str, str] = Field(default_factory=dict)
    skipped_analyzers: list[str] = Field(default_factory=list)
    analyzer_errors: list[str] = Field(default_factory=list)
    cache_hits: int = Field(default=0, ge=0)
    cache_misses: int = Field(default=0, ge=0)
    context_files: list[ContextFile] = Field(default_factory=list)
    context_conflicts: list[SourceConflict] = Field(default_factory=list)
    context_warnings: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)
    coverage: dict[str, Any] = Field(default_factory=dict)


class RunHistoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    file_paths: list[str] = Field(default_factory=list)
    file_sha256: str
    engine_version: str
    profile_id: str
    profile_version: str
    started_at: str
    finished_at: str
    duration_seconds: float = Field(ge=0.0)
    status: QaStatus
    score: float = Field(ge=0.0, le=100.0)
    issue_count: int = Field(ge=0)
    analyzer_status: dict[str, str] = Field(default_factory=dict)


@dataclass(slots=True)
class RecordFilter:
    only_translated: bool = True
    statuses: set[str] | None = None
    record_ids: set[str] | None = None
    limit: int | None = None

    def accepts(self, record: EetRecord) -> bool:
        if self.only_translated and not record.has_translation:
            return False
        if self.statuses is not None and record.status not in self.statuses:
            return False
        if self.record_ids is not None and record.record_id not in self.record_ids:
            return False
        return True


class FixProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    issue_id: str
    record_ordinal: int
    record_id: str
    analyzer: str
    rule_id: str
    level: AutofixLevel
    confidence: float
    fragment_start: int
    fragment_end: int
    before_fragment: str
    after_fragment: str
    before_text: str
    after_text: str


class FixResult(BaseModel):
    run_id: str
    file_path: str
    applied: int = 0
    skipped: int = 0
    conflicts: int = 0
    status: str = "no_changes"
    backup_path: str | None = None
    journal_path: str | None = None
    messages: list[str] = Field(default_factory=list)
    proposals: list["FixProposal"] = Field(default_factory=list)
    post_check_status: str | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


FixResult.model_rebuild()
