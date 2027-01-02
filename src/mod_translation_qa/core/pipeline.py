from __future__ import annotations

import sys
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
# Pure row-local analyzers safe to memoize across identical texts within one run (QA-B07).
_IN_RUN_MEMO_ANALYZERS = frozenset({"morphology", "syntax", "style", "semantic"})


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
        progress_callback: Callable[[int, int, int, str], None] | None = None,
        issue_callback: Callable[[Issue], None] | None = None,
        cancel_event: Any = None,
        pause_event: Any = None,
        project_context: ProjectContext | None = None,
        context_resolver: Callable[[Path], ProjectContext | None] | None = None,
    ) -> None:
        self.profile = profile
        self.config = config or QaConfig()
        self.analyzers = build_analyzers(profile, analyzers)
        self.record_filter = record_filter or RecordFilter()
        self.progress = progress
        self.progress_callback = progress_callback
        self.issue_callback = issue_callback
        self.cancel_event = cancel_event
        self.pause_event = pause_event
        self._last_progress_emit = 0.0
        self.cancelled = False
        self.project_context = project_context
        self.context_resolver = context_resolver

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
        file_coverage: list[dict[str, Any]] = []
        analyzer_checked: dict[str, int] = {name: 0 for name in self.analyzers}
        analyzer_skipped_rows: dict[str, int] = {name: 0 for name in self.analyzers}
        analyzer_err_counts: dict[str, int] = {name: 0 for name in self.analyzers}
        analyzer_elapsed_ms: dict[str, float] = {name: 0.0 for name in self.analyzers}
        analyzer_memo_hits: dict[str, int] = {name: 0 for name in self.analyzers}
        in_run_memo: dict[tuple[str, str, str, str, str], list[Issue]] = {}
        truncated_by_limit = False
        parallel_names = [name for name, analyzer in self.analyzers.items() if analyzer.thread_safe]
        executor = (
            ThreadPoolExecutor(
                max_workers=min(self.config.analyzer_workers, len(parallel_names)),
                thread_name_prefix="modqa-analyzer",
            )
            if self.config.analyzer_workers > 1 and len(parallel_names) > 1
            else None
        )
        collected_ctx_files: list = []
        collected_ctx_conflicts: list = []
        collected_ctx_warnings: list[str] = []
        seen_ctx_keys: set[tuple[str, str]] = set()
        try:
            for path in resolved:
                if self.context_resolver is not None:
                    in_run_memo.clear()
                    file_ctx = self.context_resolver(path)
                    context.project_context = file_ctx
                    dictionaries = DictionaryManager(self.profile, file_ctx)
                    context.dictionaries = dictionaries
                    morph = MorphEngine(dictionaries)
                    context.morph = morph
                    glossary_digest = glossary_hash(self.profile, file_ctx)
                    if file_ctx is not None:
                        for cf in file_ctx.files:
                            k = (str(cf.path), cf.sha256)
                            if k not in seen_ctx_keys:
                                seen_ctx_keys.add(k)
                                collected_ctx_files.append(cf)
                        collected_ctx_conflicts.extend(file_ctx.conflicts)
                        collected_ctx_warnings.extend(file_ctx.warnings)
                document = parser.open(path)
                if first_document is None:
                    first_document = document
                neighbors = RecordNeighbors()
                neighbors.index(document.iter_records())
                dictionaries.add_document_proper_names(document.iter_records())
                context.current_file_path = str(path)

                # Prewarm LanguageTool cache in batches of 80 strings instead of 1 HTTP call per record.
                if (
                    ("grammar" in self.analyzers or "spelling" in self.analyzers)
                    and self.config.language_tool
                    and self.record_filter.record_ids is None
                ):
                    from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders

                    ph_pats = self.profile.rules.placeholder_patterns
                    seen_lt: set[str] = set()
                    lt_texts: list[str] = []
                    lt_limit = self.record_filter.limit
                    for _rec in document.iter_records():
                        if self.cancel_event is not None and self.cancel_event.is_set():
                            interrupted = True
                            self.cancelled = True
                            break
                        if self.record_filter.statuses is not None and _rec.status not in self.record_filter.statuses:
                            continue
                        _kind = self.profile.classify(_rec)
                        if _kind.value in ("header", "script"):
                            continue
                        if not self.record_filter.accepts(_rec):
                            continue
                        _txt = _rec.translation or ""
                        if not _txt.strip():
                            continue
                        _masked = mask_tags_and_placeholders(_txt, ph_pats)
                        if _masked and _masked not in seen_lt and len(_masked) <= 800:
                            seen_lt.add(_masked)
                            lt_texts.append(_masked)
                            if lt_limit and len(lt_texts) >= lt_limit:
                                break
                            if len(lt_texts) >= 18_000:
                                break
                    if not self.cancelled and len(lt_texts) >= 20:
                        _cb = self.progress_callback
                        services.language_tool.check_batch(
                            lt_texts,
                            batch_size=80,
                            cancel_event=self.cancel_event,
                            progress_callback=(
                                (lambda done, tot: _cb(done, tot, 0, "LanguageTool"))
                                if _cb is not None else None
                            ),
                        )
                        if self.cancel_event is not None and self.cancel_event.is_set():
                            interrupted = True
                            self.cancelled = True
                if self.cancelled:
                    break
                f_seen = 0
                f_checked = 0
                f_trans_with = 0
                f_trans_without = 0
                f_excluded = 0
                f_unknown = 0
                f_limit_hit = False
                for record in document.iter_records():
                    stats.records_seen += 1
                    f_seen += 1
                    record.kind = self.profile.classify(record)
                    presence = classify_translation_presence(record)
                    orig_has_text = bool(record.original.strip())
                    if record.kind.value in ("header", "script"):
                        f_excluded += 1
                    elif record.kind.value == "unknown":
                        f_unknown += 1
                    elif presence == "present":
                        f_trans_with += 1
                    elif orig_has_text:
                        f_trans_without += 1
                    else:
                        f_excluded += 1

                    # Respect explicit status / record_id scope before pre-filter completeness checks (X01).
                    if self.record_filter.statuses is not None and record.status not in self.record_filter.statuses:
                        for aname in self.analyzers:
                            analyzer_skipped_rows[aname] += 1
                        continue
                    if self.record_filter.record_ids is not None and record.record_id not in self.record_filter.record_ids:
                        for aname in self.analyzers:
                            analyzer_skipped_rows[aname] += 1
                        continue
                    if not self.record_filter.accepts(record):
                        tech = self.analyzers.get("technical")
                        if isinstance(tech, TechnicalAnalyzer):
                            analyzer_checked["technical"] += 1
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
                                analyzer_err_counts["technical"] += 1
                                stats.analyzer_errors.append(
                                    f"technical at {path.name}:{record.record_id}: {type(exc).__name__}: {exc}"
                                )
                        for aname in self.analyzers:
                            if aname != "technical":
                                analyzer_skipped_rows[aname] += 1
                        continue
                    stats.records_checked += 1
                    f_checked += 1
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
                                if self.issue_callback is not None:
                                    try:
                                        self.issue_callback(issue)
                                    except Exception:
                                        pass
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
                            if presence != "present" and name != "technical":
                                analyzer_skipped_rows[name] += 1
                            else:
                                analyzer_checked[name] += 1
                            continue
                        analyzer_checked[name] += 1
                        a_t0 = time.perf_counter()
                        try:
                            memo_key = None
                            if name in _IN_RUN_MEMO_ANALYZERS and name not in futures:
                                memo_key = (
                                    name,
                                    record.identity.grup,
                                    record.identity.champ,
                                    record.original,
                                    record.translation,
                                )
                                if memo_key in in_run_memo:
                                    analyzer_memo_hits[name] += 1
                                    produced = [
                                        it.model_copy(
                                            update={
                                                "issue_id": uuid.uuid4().hex,
                                                "record_id": record.record_id,
                                                "record_uid": record.record_uid,
                                                "record_ordinal": record.ordinal,
                                                "context": dict(it.context),
                                            }
                                        )
                                        for it in in_run_memo[memo_key]
                                    ]
                                else:
                                    raw_produced = analyzer.analyze(record, context)
                                    memo_list = list(raw_produced) if raw_produced is not None else []
                                    in_run_memo[memo_key] = [it.model_copy(deep=True) for it in memo_list]
                                    produced = memo_list
                            else:
                                produced = futures[name].result() if name in futures else analyzer.analyze(record, context)
                            if produced is None:
                                continue
                            for issue in produced:
                                if issue.rule_id != "explicit_profanity" and dictionaries.is_excepted(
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
                                if self.issue_callback is not None:
                                    try:
                                        self.issue_callback(issue)
                                    except Exception:
                                        pass
                        except Exception as exc:  # noqa: BLE001 - one analyzer must not stop the run
                            stats.analyzer_status[name] = "error"
                            analyzer_err_counts[name] += 1
                            cacheable_error = cacheable_error or name in _CACHEABLE_ANALYZERS
                            stats.analyzer_errors.append(
                                f"{name} at {path.name}:{record.record_id}: {type(exc).__name__}: {exc}"
                            )
                        finally:
                            analyzer_elapsed_ms[name] += (time.perf_counter() - a_t0) * 1000.0
                    if (
                        cache_repository is not None
                        and cache_key
                        and cached_issues is None
                        and not cacheable_error
                    ):
                        cache_repository.save_issues(**cache_key, issues=cached_analyzer_issues)
                    if self.cancel_event is not None and self.cancel_event.is_set():
                        interrupted = True
                        self.cancelled = True
                        break
                    while self.pause_event is not None and self.pause_event.is_set():
                        if self.cancel_event is not None and self.cancel_event.is_set():
                            interrupted = True
                            self.cancelled = True
                            break
                        time.sleep(0.05)
                    if self.cancelled:
                        break
                    if self.progress_callback is not None:
                        import time as _time
                        now = _time.monotonic()
                        if stats.records_checked == 1 or (now - self._last_progress_emit) >= 0.25:
                            self._last_progress_emit = now
                            try:
                                grup = str(getattr(record.identity, "grup", "") or "")
                                edid = str(getattr(record.identity, "edid", "") or getattr(record.identity, "form_id", "") or "")
                                self.progress_callback(
                                    stats.records_checked,
                                    int(getattr(document, "expected_blocks", 0) or 0),
                                    len(issues),
                                    f"{grup} · {edid}" if edid else grup,
                                )
                            except Exception:
                                pass
                    if self.progress and self.config.progress_every and stats.records_checked % self.config.progress_every == 0:
                        print(
                            f"checked {stats.records_checked:,} records, {len(issues):,} issues",
                            file=sys.stderr,
                        )
                    if self.record_filter.limit and stats.records_checked >= self.record_filter.limit:
                        f_limit_hit = True
                        truncated_by_limit = True
                        break
                zero_reason = None
                if f_seen == 0:
                    zero_reason = "no_eet_records" if document.root_tag else "empty_file"
                elif f_checked == 0:
                    if self.record_filter.statuses is not None:
                        zero_reason = "filtered_by_status"
                    elif self.record_filter.record_ids is not None:
                        zero_reason = "filtered_by_record_id"
                    elif self.record_filter.only_translated:
                        zero_reason = "no_translated_records"
                    else:
                        zero_reason = "zero_records_checked"
                file_coverage.append({
                    "file_path": str(path),
                    "sha256": document.raw_sha256,
                    "root_tag": document.root_tag,
                    "records_seen": f_seen,
                    "records_checked": f_checked,
                    "translatable_with_text": f_trans_with,
                    "translatable_without_text": f_trans_without,
                    "excluded_by_rule": f_excluded,
                    "unknown_purpose": f_unknown,
                    "truncated_by_limit": f_limit_hit,
                    "zero_coverage_reason": zero_reason,
                })
                if self.cancelled:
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
                                if issue.rule_id != "explicit_profanity" and dictionaries.is_excepted(
                                    issue.analyzer,
                                    issue.rule_id,
                                    issue.translated_text,
                                    issue.original_fragment,
                                ):
                                    continue
                                if not issue.chunk:
                                    src_path = Path(issue.file_path) if issue.file_path else resolved[0]
                                    issue.chunk = str(
                                        issue.context.get("chunk")
                                        or chunk_label(src_path, self.config.chunk_patterns)
                                    )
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
        # X08: Deterministic ordering across repeated runs on the same snapshot
        issues.sort(
            key=lambda i: (
                i.file_path,
                i.record_ordinal,
                i.record_id,
                -1 if i.fragment_start is None else i.fragment_start,
                -1 if i.fragment_end is None else i.fragment_end,
                i.analyzer,
                i.rule_id,
                i.original_fragment,
                i.message,
            )
        )
        status_map = self._analyzer_status(stats, services)
        limitations: list[str] = []
        if interrupted:
            limitations.append("interrupted")
        if stats.records_seen == 0:
            limitations.append("no_eet_records")
        elif stats.records_checked == 0:
            limitations.append("zero_records_checked")
        if truncated_by_limit:
            limitations.append(f"truncated_by_limit:{self.record_filter.limit}")
        if self.record_filter.statuses is not None:
            limitations.append("filtered_by_status")
        if self.record_filter.record_ids is not None:
            limitations.append("filtered_by_record_id")
        for aname, astatus in status_map.items():
            if astatus not in ("ok", "fallback_no_hunspell"):
                limitations.append(f"analyzer_{astatus}:{aname}")

        execution_state = "interrupted" if interrupted else ("error" if stats.records_seen == 0 else "completed")
        if stats.records_seen == 0 or (stats.records_checked == 0 and not issues):
            scope_state = "empty"
        elif limitations:
            scope_state = "partial"
        else:
            scope_state = "full"
        complete_check = execution_state == "completed" and scope_state == "full"

        analyzer_coverage = {
            name: {
                "status": status_map.get(name, "ok"),
                "records_checked": analyzer_checked.get(name, 0),
                "skipped_records": analyzer_skipped_rows.get(name, 0),
                "error_count": analyzer_err_counts.get(name, 0),
                "elapsed_ms": round(analyzer_elapsed_ms.get(name, 0.0), 2),
                "memo_hits": analyzer_memo_hits.get(name, 0),
            }
            for name in self.analyzers
        }
        total_memo_hits = sum(analyzer_memo_hits.values())
        coverage_report: dict[str, Any] = {
            "execution": execution_state,
            "scope": scope_state,
            "complete_check": complete_check,
            "limitations": limitations,
            "files": file_coverage,
            "analyzers": analyzer_coverage,
            "cache": {
                "hits": cache_hits,
                "misses": cache_misses,
                "hit_ratio": round(cache_hits / max(1, cache_hits + cache_misses), 4),
                "in_run_memo_hits": total_memo_hits,
            },
        }

        summary = summarize(issues, records_checked=stats.records_checked)
        status = qa_status(
            issues,
            analyzer_errors=stats.analyzer_errors,
            interrupted=interrupted,
            records_seen=stats.records_seen,
            records_checked=stats.records_checked,
            complete_check=complete_check,
        )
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
            context_files=collected_ctx_files if self.context_resolver is not None else (self.project_context.files if self.project_context else []),
            context_conflicts=collected_ctx_conflicts if self.context_resolver is not None else (self.project_context.conflicts if self.project_context else []),
            context_warnings=collected_ctx_warnings if self.context_resolver is not None else (self.project_context.warnings if self.project_context else []),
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
            coverage=coverage_report,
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
