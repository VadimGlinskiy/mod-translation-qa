from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field

from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.core.models import EetRecord, Issue
from mod_translation_qa.core.services import Services
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.profiles.base import AnalyzerConfig, Profile


@dataclass
class RunStats:
    records_seen: int = 0
    records_checked: int = 0
    issues: int = 0
    analyzer_status: dict[str, str] = field(default_factory=dict)
    analyzer_errors: list[str] = field(default_factory=list)


@dataclass
class AnalyzerContext:
    profile: Profile
    dictionaries: DictionaryManager
    morph: MorphEngine
    services: Services
    config: QaConfig
    stats: RunStats
    project_context: ProjectContext | None = None
    current_file_path: str = ""


class BaseAnalyzer(ABC):
    name: str = "base"
    thread_safe: bool = False

    def __init__(self, config: AnalyzerConfig | None = None) -> None:
        self.config = config or AnalyzerConfig()

    @property
    def options(self) -> dict:
        return self.config.options

    def option(self, key: str, default):
        return self.options.get(key, default)

    @abstractmethod
    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        raise NotImplementedError

    def finalize(self, context: AnalyzerContext) -> Iterable[Issue]:
        return ()


def make_issue(
    record: EetRecord,
    *,
    analyzer: str,
    rule_id: str,
    severity,
    category,
    message: str,
    original_fragment: str = "",
    suggestion: str | None = None,
    fragment_start: int | None = None,
    fragment_end: int | None = None,
    confidence: float = 1.0,
    autofix_level=None,
    source: str = "",
    evidence: list[str] | None = None,
    context: dict | None = None,
) -> Issue:
    from mod_translation_qa.core.models import AutofixLevel

    return Issue(
        record_id=record.record_id,
        record_uid=record.record_uid,
        record_ordinal=record.ordinal,
        analyzer=analyzer,
        rule_id=rule_id,
        severity=severity,
        category=category,
        message=message,
        original_text=record.original,
        translated_text=record.translation,
        original_fragment=original_fragment,
        suggestion=suggestion,
        fragment_start=fragment_start,
        fragment_end=fragment_end,
        confidence=confidence,
        autofix_level=autofix_level or AutofixLevel.NONE,
        source=source,
        evidence=evidence or [],
        context=context or {},
    )
