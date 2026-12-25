from __future__ import annotations

import sys
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from mod_translation_qa._version import __version__
from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
from mod_translation_qa.analyzers.technical import TechnicalAnalyzer, classify_translation_presence
from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.context.records import RecordNeighbors
from mod_translation_qa.core.exceptions import QaError
from mod_translation_qa.core.models import (
    DocumentInfoModel,
    EetRecord,
    Issue,
    QaRunResult,
    RecordFilter,
)
from mod_translation_qa.core.registry import ANALYZER_ORDER, build_analyzers
from mod_translation_qa.core.scoring import qa_status, score_issues, summarize
from mod_translation_qa.core.services import Services
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.profiles.base import Profile
from mod_translation_qa.reports.file_groups import chunk_label
from mod_translation_qa.storage.cache import analyzer_set_hash, glossary_hash, record_cache_hash
from mod_translation_qa.storage.database import init_db, open_db
from mod_translation_qa.storage.repositories import QaRepository, RecordCacheRepository

_CACHEABLE_ANALYZERS = frozenset(
    {
        "technical",
        "game_rules",
        "terminology",
        "morphology",
        "syntax",
        "style",
        "semantic",
        "context_plot",
    }
)


def _materialize_analyzer(analyzer, record: EetRecord, context: AnalyzerContext) -> list[Issue] | None:
    produced = analyzer.analyze(record, context)
    return list(produced) if produced is not None else None


class Pipeline:
    def __init__(
        self,
        profile: Profile,
        config: QaConfig | None = None,
        *,
        analyzers: set[str] | None = None,
        record_filter: RecordFilter | None = None,
        progress: bool = True,
        project_context: ProjectContext | None = None,
    ) -> None:
        self.profile = profile
        self.config = config or QaConfig()
        self.analyzers = build_analyzers(profile, analyzers)
        self.record_filter = record_filter or RecordFilter()
        self.progress = progress
        self.project_context = project_context

    def run(self, path: str | Path) -> QaRunResult:
        return self.run_many([path])

    def run_many(self, paths: list[str | Path]) -> QaRunResult:
        if not paths:
            raise QaError("No XML files to check")
        resolved = [Path(p).resolve() for p in paths]
        started_at = datetime.now(timezone.utc)
        timer = time.perf_counter()
        parser = EetParser(
            max_file_bytes=self.config.max_file_bytes,
            max_field_chars=self.config.max_field_chars,
        )
        dictionaries = DictionaryManager(self.profile, self.project_context)
        morph = MorphEngine(dictionaries)
        services = Services(self.config)
        cache_connection = None
        cache_repository = None
        cache_project_id = None
        if self.config.db_path is not None:
            init_db(self.config.db_path)
            cache_connection = open_db(self.config.db_path)
            cache_project_id = QaRepository(cache_connection).ensure_project(
                resolved[0].parent.name or "default", str(resolved[0].parent)
            )
            cache_connection.commit()
            cache_repository = RecordCacheRepository(cache_connection)
        glossary_digest = glossary_hash(self.profile, self.project_context)
        analyzer_digest = analyzer_set_hash(self.analyzers)
        stats = RunStats()
        context = AnalyzerContext(
            profile=self.profile,
            dictionaries=dictionaries,
            morph=morph,
            services=services,
            config=self.config,
            stats=stats,
            project_context=self.project_context,
        )
        issues: list[Issue] = []
        cache_hits = 0
        cache_misses = 0
        interrupted = False
        first_document = None
        parallel_names = [name for name, analyzer in self.analyzers.items() if analyzer.thread_safe]
        executor = (
            ThreadPoolExecutor(
                max_workers=min(self.config.analyzer_workers, len(parallel_names)),
                thread_name_prefix="modqa-analyzer",
            )
            if self.config.analyzer_workers > 1 and len(parallel_names) > 1
            else None
        )
        try:
            for path in resolved:
                document = parser.open(path)
                if first_document is None:
                    first_document = document
                neighbors = RecordNeighbors()
                neighbors.index(document.iter_records())
                context.current_file_path = str(path)
                for record in document.iter_records():
                    stats.records_seen += 1
                    record.kind = self.profile.classify(record)
                    # Respect explicit status / record_id scope before pre-filter completeness checks (X01).
                    if self.record_filter.statuses is not None and record.status not in self.record_filter.statuses:
                        continue
                    if self.record_filter.record_ids is not None and record.record_id not in self.record_filter.record_ids:
                        continue
                    presence = classify_translation_presence(record)
                    if not self.record_filter.accepts(record):
                        tech = self.analyzers.get("technical")
                        if isinstance(tech, TechnicalAnalyzer):
                            try:
                                for issue in tech.check_completeness(record, context):
                                    if dictionaries.is_excepted(
                                        issue.analyzer,
                                        issue.rule_id,
                                        record.translation,
                                        issue.original_fragment,
                                    ):
                                        continue
                                    issue.file_path = str(path)
                                    issue.chunk = str(
                                        issue.context.get("chunk")
                                        or chunk_label(path, self.config.chunk_patterns)
                                    )
                                    if not issue.evidence:
                                        if issue.source and issue.source != "profile":
                                            issue.evidence = [issue.source]
                                        elif self.project_context:
                                            issue.evidence = ["profile:" + self.profile.meta.id]
                                    issue.context = neighbors.enrich_issue_context(record, issue.context)
                                    issues.append(issue)
                            except Exception as exc:  # noqa: BLE001
                                stats.analyzer_status["technical"] = "error"
                                stats.analyzer_errors.append(
                                    f"technical at {path.name}:{record.record_id}: {type(exc).__name__}: {exc}"
                                )
                        continue
                    stats.records_checked += 1
                    cached_issues = None
                    cache_key: dict = {}
                    if cache_repository is not None and cache_project_id is not None and _CACHEABLE_ANALYZERS.intersection(self.analyzers):
                        cache_key = {
                            "project_id": cache_project_id,
                            "file_path": str(path),
                            "record_uid": record.record_uid,
                            "record_id": record.record_id,
                            "content_hash": record_cache_hash(
                                record,
                                engine_version=__version__,
                                profile_id=self.profile.meta.id,
                                profile_version=self.profile.version,
                                glossary_digest=glossary_digest,
                                analyzer_digest=analyzer_digest,
                            ),
                            "engine_version": __version__,
                            "profile_id": self.profile.meta.id,
                            "profile_version": self.profile.version,
                            "glossary_hash": glossary_digest,
                            "analyzer_set_hash": analyzer_digest,
                        }
                        cached_issues = cache_repository.get_issues(**cache_key)
                        if cached_issues is None:
                            cache_misses += 1
                        else:
                            cache_hits += 1
                            for issue in cached_issues:
                                issue.issue_id = uuid.uuid4().hex
                                issue.record_ordinal = record.ordinal
                                issue.file_path = str(path)
                                issue.chunk = str(
                                    issue.context.get("chunk")
                                    or chunk_label(path, self.config.chunk_patterns)
                                )
                                issue.context = neighbors.enrich_issue_context(record, issue.context)
                                issues.append(issue)
                    cached_analyzer_issues: list[Issue] = []
                    cacheable_error = False
                    active_names = [
                        name
                        for name in self.analyzers
                        if (cached_issues is None or name not in _CACHEABLE_ANALYZERS)
                        and (presence == "present" or name == "technical")
                    ]
                    active_parallel_names = [
                        name
                        for name in active_names
                        if name in parallel_names
                    ]
                    futures: dict[str, Future[list[Issue] | None]] = {}
                    if executor is not None and len(active_parallel_names) > 1:
                        futures = {
                            name: executor.submit(
                                _materialize_analyzer,
                                self.analyzers[name],
                                record,
                                context,
                            )
                            for name in active_parallel_names
                        }
                    for name, analyzer in self.analyzers.items():
                        if name not in active_names:
                            continue
                        try:
                            produced = futures[name].result() if name in futures else analyzer.analyze(record, context)
                            if produced is None:
                                continue
                            for issue in produced:
                                if dictionaries.is_excepted(
                                    issue.analyzer,
                                    issue.rule_id,
                                    record.translation,
                                    issue.original_fragment,
                                ):
                                    continue
                                issue.file_path = str(path)
                                issue.chunk = str(
                                    issue.context.get("chunk")
                                    or chunk_label(path, self.config.chunk_patterns)
                                )
                                if not issue.evidence:
                                    if issue.source and issue.source != "profile":
                                        issue.evidence = [issue.source]
                                    elif self.project_context:
                                        issue.evidence = ["profile:" + self.profile.meta.id]
                                if name in _CACHEABLE_ANALYZERS:
                                    cached_analyzer_issues.append(issue.model_copy(deep=True))
                                issue.context = neighbors.enrich_issue_context(record, issue.context)
                                issues.append(issue)
                        except Exception as exc:  # noqa: BLE001 - one analyzer must not stop the run
                            stats.analyzer_status[name] = "error"
                            cacheable_error = cacheable_error or name in _CACHEABLE_ANALYZERS
                            stats.analyzer_errors.append(
                                f"{name} at {path.name}:{record.record_id}: {type(exc).__name__}: {exc}"
                            )
                    if (
                        cache_repository is not None
                        and cache_key
                        and cached_issues is None
                        and not cacheable_error
                    ):
                        cache_repository.save_issues(**cache_key, issues=cached_analyzer_issues)
                    if self.progress and self.config.progress_every and stats.records_checked % self.config.progress_every == 0:
                        print(
                            f"checked {stats.records_checked:,} records, {len(issues):,} issues",
                            file=sys.stderr,
                        )
                    if self.record_filter.limit and stats.records_checked >= self.record_filter.limit:
                        break
                if self.record_filter.limit and stats.records_checked >= self.record_filter.limit:
                    break
        except KeyboardInterrupt:
            interrupted = True
            stats.analyzer_errors.append("interrupted by user")
        finally:
            try:
                if not interrupted:
                    for name, analyzer in self.analyzers.items():
                        try:
                            produced = analyzer.finalize(context)
                            if produced is None:
                                continue
                            for issue in produced:
                                issues.append(issue)
                        except KeyboardInterrupt:
                            interrupted = True
                            stats.analyzer_errors.append("interrupted by user")
                            break
                        except Exception as exc:  # noqa: BLE001
                            stats.analyzer_status[name] = "error"
                            stats.analyzer_errors.append(f"{name}.finalize: {type(exc).__name__}: {exc}")
            finally:
                try:
                    if executor is not None:
                        executor.shutdown(wait=True, cancel_futures=True)
                finally:
                    try:
                        services.close()
                    finally:
                        if cache_connection is not None:
                            cache_connection.close()

        assert first_document is not None
        status_map = self._analyzer_status(stats, services)
        summary = summarize(issues, records_checked=stats.records_checked)
        status = qa_status(issues, analyzer_errors=stats.analyzer_errors, interrupted=interrupted)
        finished_at = datetime.now(timezone.utc)
        info = first_document.info(record_count=stats.records_seen)
        return QaRunResult(
            engine_version=__version__,
            profile_id=self.profile.meta.id,
            profile_version=self.profile.version,
            file_path=str(resolved[0]),
            file_sha256=first_document.raw_sha256,
            started_at=started_at.isoformat(),
            finished_at=finished_at.isoformat(),
            duration_seconds=round(time.perf_counter() - timer, 3),
            document=DocumentInfoModel(**asdict(info)),
            status=status,
            score=round(score_issues(issues), 2),
            issues=issues,
            summary=summary,
            analyzer_status=status_map,
            skipped_analyzers=[name for name in ANALYZER_ORDER if name not in self.analyzers],
            analyzer_errors=stats.analyzer_errors,
            cache_hits=cache_hits,
            cache_misses=cache_misses,
            context_files=self.project_context.files if self.project_context else [],
            context_conflicts=self.project_context.conflicts if self.project_context else [],
            context_warnings=self.project_context.warnings if self.project_context else [],
            files=[str(p) for p in resolved],
            options={
                "analyzers": list(self.analyzers),
                "only_translated": self.record_filter.only_translated,
                "statuses": sorted(self.record_filter.statuses) if self.record_filter.statuses else None,
                "limit": self.record_filter.limit,
                "analyzer_workers": self.config.analyzer_workers,
                "interrupted": interrupted,
                "chunk_patterns": list(self.config.chunk_patterns),
            },
        )

    def _analyzer_status(self, stats: RunStats, services: Services) -> dict[str, str]:
        service_status = services.status()
        result: dict[str, str] = {}
        for name in self.analyzers:
            if stats.analyzer_status.get(name) == "error":
                result[name] = "error"
            elif name == "spelling":
                lt_ok = service_status.get("language_tool") in {"ok", "not_started"}
                hs_ok = service_status.get("hunspell") in {"ok", "not_started"}
                if not lt_ok and not hs_ok:
                    result[name] = "unavailable"
                elif not lt_ok or not hs_ok:
                    result[name] = "partial"
                else:
                    result[name] = "ok"
            elif name == "grammar":
                result[name] = "ok" if service_status.get("language_tool") in {"ok", "not_started"} else "unavailable"
            else:
                result[name] = "ok"
        return result
