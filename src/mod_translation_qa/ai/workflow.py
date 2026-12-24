from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import EetRecord, Issue, Severity
from mod_translation_qa.parsers.eet_parser import EetParser

_CANDIDATE_ANALYZERS = {
    "technical",
    "game_rules",
    "terminology",
    "morphology",
    "consistency",
    "context_plot",
    "semantic",
}


@dataclass(frozen=True, slots=True)
class AiReviewCandidate:
    file_path: Path
    file_sha256: str
    record: EetRecord
    issues: list[Issue]
    project_context: ProjectContext


def collect_ai_candidate(
    file_path: str | Path,
    profile: str,
    record_id: str,
    *,
    record_ordinal: int | None = None,
    max_file_bytes: int = 512 * 1024 * 1024,
    max_field_chars: int = 5_000_000,
) -> AiReviewCandidate:
    target = Path(file_path).resolve()
    if not target.is_file():
        raise ValueError(f"XML file not found: {target}")
    parser = EetParser(max_file_bytes=max_file_bytes, max_field_chars=max_field_chars)
    document = parser.open(target)
    records = [
        record
        for record in document.iter_records()
        if record.record_id == record_id
        and (record_ordinal is None or record.ordinal == record_ordinal)
    ]
    if not records:
        raise ValueError(f"record not found: {record_id}")
    if len(records) > 1:
        raise ValueError("record ID occurs more than once; specify --ordinal")
    record = records[0]
    project_context = ContextDiscovery().discover(target)
    qa = QAEngine(
        profile,
        QaConfig(
            language_tool=False,
            max_file_bytes=max_file_bytes,
            max_field_chars=max_field_chars,
            progress_every=0,
        ),
    )
    result = qa.check_file(
        target,
        analyzers=_CANDIDATE_ANALYZERS,
        only_translated=False,
        record_ids={record_id},
        progress=False,
        context=project_context,
    )
    issues = [
        issue
        for issue in result.issues
        if issue.record_ordinal == record.ordinal
        and (
            issue.severity in {Severity.CRITICAL, Severity.ERROR, Severity.WARNING}
            or issue.confidence <= 0.6
        )
    ]
    if not issues:
        raise ValueError("record has no suspicious findings from the local candidate analyzers")
    return AiReviewCandidate(target, document.raw_sha256, record, issues, project_context)
