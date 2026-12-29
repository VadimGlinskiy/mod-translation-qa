"""Transport-isolated JSON Lines worker over stdio (DESK-04).

Only registered methods are dispatched. stdout carries protocol JSONL strictly;
diagnostics go to stderr without full user text.
"""
from __future__ import annotations

import json
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, TextIO

from mod_translation_qa import __version__
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import QaRunResult
from mod_translation_qa.core.registry import ANALYZER_ORDER
from mod_translation_qa.profiles.loader import list_profiles
from mod_translation_qa.reports.html_report import write_html_report
from mod_translation_qa.reports.json_report import write_json_report
from mod_translation_qa.services import EditingService, ProjectService, ServiceError

PROTOCOL_VERSION = "1.0"
MAX_LINE_BYTES = 8 * 1024 * 1024  # 8 MiB
_ISSUE_BATCH_SIZE = 100


class WorkerServer:
    def __init__(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self._out_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self.project: ProjectService | None = None
        self.editor: EditingService | None = None
        self.last_result: QaRunResult | None = None
        self.last_run_id: str = ""
        self.last_cache_key: str = ""
        self.last_summary: dict[str, Any] = {}
        self._baseline_translations: dict[str, str] = {}
        self._run_snapshots: dict[str, dict[str, Any]] = {}
        self._draft_revisions: dict[str, int] = {}
        self._methods: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "engine.info": self._engine_info,
            "engine.health": self._engine_health,
            "profiles.list": self._profiles_list,
            "analyzers.list": self._analyzers_list,
            "rules.catalog": self._rules_catalog,
            "project.inspect": self._project_inspect,
            "context.discover": self._context_discover,
            "project.open": self._project_open,
            "project.check_version": self._project_check_version,
            "project.sync_external": self._project_sync_external,
            "project.resume": self._project_resume,
            "project.close": self._project_close,
            "check.start": self._check_start,
            "check.cancel": self._check_cancel,
            "check.pause": self._check_pause,
            "check.resume": self._check_resume,
            "issues.list": self._issues_list,
            "issues.get": self._issues_get,
            "record.get": self._record_get,
            "record.context": self._record_context,
            "terms.search": self._terms_search,
            "terms.variants": self._terms_variants,
            "record.validate": self._record_validate,
            "record.recheck": self._record_recheck,
            "patch.apply": self._patch_apply,
            "patch.bulk_replace": self._patch_bulk_replace,
            "history.list": self._history_list,
            "history.undo": self._history_undo,
            "decision.save": self._decision_save,
            "decisions.export": self._decisions_export,
            "report.export": self._report_export,
            "report.import_json": self._report_import_json,
            "runs.list": self._runs_list,
            "runs.compare": self._runs_compare,
        }

    def _emit(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._out_lock:
            self.stdout.write(line)
            self.stdout.flush()

    def _log(self, message: str) -> None:
        self.stderr.write(f"[modqa-worker] {message}\n")
        self.stderr.flush()

    def _require_project(self) -> tuple[ProjectService, EditingService]:
        if self.project is None or self.editor is None:
            raise ServiceError("bad_request", "no project is open; call project.open first")
        return self.project, self.editor

    def handle_line(self, raw_line: str) -> None:
        if len(raw_line.encode("utf-8")) > MAX_LINE_BYTES:
            self._emit({
                "request_id": None,
                "ok": False,
                "error": {"code": "payload_too_large", "message": f"line exceeds {MAX_LINE_BYTES} bytes"},
            })
            return
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            self._emit({
                "request_id": None,
                "ok": False,
                "error": {"code": "bad_request", "message": f"invalid JSON: {exc.msg}"},
            })
            return
        if not isinstance(msg, dict):
            self._emit({
                "request_id": None,
                "ok": False,
                "error": {"code": "bad_request", "message": "message must be a JSON object"},
            })
            return
        req_id = msg.get("request_id")
        method = msg.get("method")
        params = msg.get("params") or {}
        if not isinstance(method, str) or not isinstance(params, dict):
            self._emit({
                "request_id": req_id,
                "ok": False,
                "error": {"code": "bad_request", "message": "method (str) and params (object) required"},
            })
            return
        handler = self._methods.get(method)
        if handler is None:
            self._emit({
                "request_id": req_id,
                "ok": False,
                "error": {"code": "method_not_found", "message": f"unknown method: {method}"},
            })
            return
        try:
            result = handler(params)
            self._emit({"request_id": req_id, "ok": True, "result": result})
        except ServiceError as exc:
            self._emit({"request_id": req_id, "ok": False, "error": {"code": exc.code, "message": exc.message}})
        except Exception as exc:
            self._log(f"error in {method}: {type(exc).__name__}")
            self._emit({
                "request_id": req_id,
                "ok": False,
                "error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"},
            })

    def serve_forever(self) -> int:
        self._log(f"started protocol={PROTOCOL_VERSION} engine={__version__}")
        try:
            for line in self.stdin:
                stripped = line.strip()
                if not stripped:
                    continue
                self.handle_line(stripped)
        finally:
            self._close_resources()
            self._log("stopped")
        return 0

    def _close_resources(self) -> None:
        if self.project is not None:
            self.project.close_project()
        self.project = None
        self.editor = None
        self.last_result = None

    # --- Engine metadata ---
    def _engine_info(self, params: dict[str, Any]) -> dict[str, Any]:
        requested = params.get("protocol_version")
        if requested is not None and str(requested) != PROTOCOL_VERSION:
            raise ServiceError(
                "bad_request",
                f"protocol mismatch: client={requested}, worker={PROTOCOL_VERSION}",
            )
        return {
            "protocol_version": PROTOCOL_VERSION,
            "engine_version": __version__,
            "methods": sorted(self._methods.keys()),
            "max_line_bytes": MAX_LINE_BYTES,
            "capabilities": {
                "streaming_issues": True,
                "pause_resume": True,
                "cancel": True,
                "per_record_undo": True,
                "safe_bulk_replace": True,
            },
        }

    def _engine_health(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "ok",
            "project_open": self.project is not None,
            "has_result": self.last_result is not None,
            "run_id": self.last_run_id,
        }

    def _profiles_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        profiles = list_profiles()
        return {"profiles": [str(p) for p in profiles]}

    def _analyzers_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        from mod_translation_qa.services.catalog import get_analyzers_catalog

        return get_analyzers_catalog()

    def _rules_catalog(self, _params: dict[str, Any]) -> dict[str, Any]:
        catalog_path = Path(__file__).resolve().parent.parent / "resources" / "rules" / "common.ru.json"
        if not catalog_path.is_file():
            return {"rules": {}}
        try:
            data = json.loads(catalog_path.read_text(encoding="utf-8"))
            return {"rules": data if isinstance(data, dict) else {}}
        except (OSError, json.JSONDecodeError):
            return {"rules": {}}

    # --- Project lifecycle ---
    def _project_inspect(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_xml = str(params.get("xml_path") or "")
        if not raw_xml:
            raise ServiceError("bad_request", "xml_path is required")
        from mod_translation_qa.services.preflight import inspect_xml

        return inspect_xml(raw_xml)

    def _context_discover(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        from mod_translation_qa.context.discovery import ContextDiscovery, _load_reference_pairs

        ctx = ContextDiscovery().discover(proj.xml_path)
        bdd_raw = str(params.get("bdd_path") or "").strip()
        bdd_loaded = False
        if bdd_raw:
            bdd = Path(bdd_raw)
            if not bdd.is_file():
                raise ServiceError("not_found", f"BDD database not found: {bdd}")
            ctx.reference_pairs.extend(_load_reference_pairs(bdd, "bdd_database", ctx))
            bdd_loaded = True
        return {
            "xml_path": str(proj.xml_path),
            "bdd_loaded": bdd_loaded,
            "files": [
                {"kind": f.kind, "path": str(f.path), "binding": getattr(f, "binding", "")}
                for f in getattr(ctx, "files", [])
            ],
            "glossary_count": len(getattr(ctx, "glossary", []) or []),
            "reference_pairs_count": len(getattr(ctx, "reference_pairs", []) or []),
            "warnings": list(getattr(ctx, "warnings", []) or []),
        }

    def _project_open(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_xml = str(params.get("xml_path") or "")
        if not raw_xml:
            raise ServiceError("bad_request", "xml_path is required")
        xml_path = Path(raw_xml)
        if not xml_path.is_file():
            raise ServiceError("not_found", f"xml file not found: {xml_path}")
        profile_id = str(params.get("profile_id") or "skyrim")
        read_only = bool(params.get("read_only", False))
        self.project = ProjectService(xml_path, profile_id=profile_id, read_only=read_only)
        state = self.project.open_project()
        self.editor = EditingService(
            xml_path,
            profile_id=profile_id,
            read_only=read_only,
            backup_dir=self.project.backup_dir,
            journal_dir=self.project.journal_dir,
            decisions_path=self.project.decisions_path,
        )
        self.last_result = None
        self.last_run_id = ""
        self.last_cache_key = ""
        self.last_summary = {}
        try:
            self._baseline_translations = self._snapshot_translations(xml_path)
        except Exception:
            self._baseline_translations = {}
        return {"project": state.to_dict()}

    def _snapshot_translations(self, xml_path: Path) -> dict[str, str]:
        from mod_translation_qa.core.models import sha256_text
        from mod_translation_qa.parsers.eet_parser import EetParser

        return {
            rec.record_id: sha256_text(rec.translation or "")
            for rec in EetParser().iter_records(xml_path)
        }

    def _project_check_version(self, _params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        stale, report_sha, current_sha = proj.check_version(self.last_result)
        diff_summary: dict[str, Any] | None = None
        if stale and self._baseline_translations and proj.xml_path.is_file():
            try:
                cur_map = self._snapshot_translations(proj.xml_path)
                old_keys = set(self._baseline_translations)
                cur_keys = set(cur_map)
                added = sorted(cur_keys - old_keys)
                removed = sorted(old_keys - cur_keys)
                modified = sorted(k for k in (old_keys & cur_keys) if cur_map[k] != self._baseline_translations[k])
                diff_summary = {
                    "added_count": len(added),
                    "removed_count": len(removed),
                    "modified_count": len(modified),
                    "added_ids": added[:10],
                    "removed_ids": removed[:10],
                    "modified_ids": modified[:10],
                }
            except Exception:
                diff_summary = None
        return {
            "stale": stale,
            "report_sha256": report_sha,
            "current_sha256": current_sha,
            "diff_summary": diff_summary,
        }

    def _project_sync_external(self, _params: dict[str, Any]) -> dict[str, Any]:
        """Incrementally re-check only records modified externally (e.g. by an AI agent)."""
        proj, _editor = self._require_project()
        if self.last_result is None or not proj.xml_path.is_file():
            return {"changed": False, "synced": False}
        from mod_translation_qa.services.safety import sha256_file

        current_sha = sha256_file(proj.xml_path)
        old_sha = str(getattr(self.last_result, "file_sha256", "") or "")
        if old_sha and current_sha == old_sha:
            return {"changed": False, "synced": False, "current_sha256": current_sha}
        if not self._baseline_translations:
            return {"changed": True, "synced": False, "reason": "no_baseline", "current_sha256": current_sha}

        cur_map = self._snapshot_translations(proj.xml_path)
        old_keys = set(self._baseline_translations)
        cur_keys = set(cur_map)
        added = sorted(cur_keys - old_keys)
        removed = sorted(old_keys - cur_keys)
        modified = sorted(k for k in (old_keys & cur_keys) if cur_map[k] != self._baseline_translations[k])
        to_recheck = set(added) | set(modified)
        removed_set = set(removed)
        if not to_recheck and not removed_set:
            self._baseline_translations = cur_map
            return {"changed": False, "synced": True, "current_sha256": current_sha, "modified_ids": []}

        fresh_kept = []
        if to_recheck:
            cfg = QaConfig(language_tool=False)
            engine = QAEngine(proj.profile_id, cfg)
            fresh = engine.check_file(
                proj.xml_path,
                record_ids=to_recheck,
                only_translated=False,
                progress=False,
            )
            fresh_kept, _ = EditingService.filter_suppressed_issues(proj.xml_path, fresh.issues)
        drop_ids = to_recheck | removed_set
        old_kept = [i for i in self.last_result.issues if i.record_id not in drop_ids]
        old_dropped_count = len(self.last_result.issues) - len(old_kept)
        new_issues = old_kept + fresh_kept
        self.last_result.issues = new_issues
        try:
            self.last_result.file_sha256 = current_sha
        except Exception:
            pass
        self.last_summary["total"] = len(new_issues)
        self._baseline_translations = cur_map
        return {
            "changed": True,
            "synced": True,
            "current_sha256": current_sha,
            "modified_ids": sorted(to_recheck),
            "removed_ids": removed,
            "removed_issues": max(0, old_dropped_count - len(fresh_kept)),
            "added_issues": max(0, len(fresh_kept) - old_dropped_count),
            "total": len(new_issues),
        }

    def _project_resume(self, params: dict[str, Any]) -> dict[str, Any]:
        if "xml_path" in params:
            self._project_open(params)
        proj, _editor = self._require_project()
        state, review_state = proj.resume_project(last_run_id=self.last_run_id)
        return {"project": state.to_dict(), "review_state": review_state}

    def _project_close(self, _params: dict[str, Any]) -> dict[str, Any]:
        self._close_resources()
        return {"closed": True}

    # --- Checking & streaming events ---
    def _check_start(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        self._cancel_event.clear()
        self._pause_event.clear()

        raw_analyzers = params.get("analyzers")
        analyzers = {str(a) for a in raw_analyzers} if isinstance(raw_analyzers, list) and raw_analyzers else None
        only_translated = bool(params.get("only_translated", True))
        language_tool = bool(params.get("language_tool", False))
        bdd_path = params.get("bdd_path")
        force_rerun = bool(params.get("force", False))

        from mod_translation_qa.services.safety import sha256_file
        from mod_translation_qa.services.validation import cache_key_for_run

        file_sha = sha256_file(proj.xml_path)
        bdd_sha = ""
        bdd_obj: Path | None = None
        if bdd_path:
            bdd_obj = Path(str(bdd_path))
            if not bdd_obj.is_file():
                raise ServiceError("not_found", f"BDD database not found: {bdd_obj}")
            bdd_sha = sha256_file(bdd_obj)

        cache_key = cache_key_for_run(
            profile_id=proj.profile_id,
            file_sha256=file_sha,
            analyzers=analyzers if analyzers is not None else ANALYZER_ORDER,
            bdd_sha256=bdd_sha,
            settings={"only_translated": only_translated, "language_tool": language_tool},
        )
        if not force_rerun and self.last_result is not None and self.last_cache_key == cache_key:
            self._emit({
                "event": "check.progress",
                "run_id": self.last_run_id,
                "data": {"phase": "done", "processed": self.last_summary.get("records_checked", 0), "total": self.last_summary.get("records_checked", 0)},
            })
            return {
                "run_id": self.last_run_id,
                "summary": self.last_summary,
                "cancelled": False,
                "cache_hit": True,
                "cache_key": cache_key,
            }

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        self.last_run_id = run_id

        self._emit({"event": "check.progress", "run_id": run_id, "data": {"phase": "loading", "processed": 0, "total": None}})
        cfg = QaConfig(language_tool=language_tool)
        engine = QAEngine(proj.profile_id, cfg)
        extra_kwargs: dict[str, Any] = {}
        if bdd_obj is not None:
            from mod_translation_qa.context.discovery import ContextDiscovery, _load_reference_pairs
            ctx = ContextDiscovery().discover(proj.xml_path)
            ctx.reference_pairs.extend(_load_reference_pairs(bdd_obj, "bdd_database", ctx))
            extra_kwargs["context"] = ctx

        def _on_progress(processed: int, total: int, issues_count: int, entity: str) -> None:
            self._emit({
                "event": "check.progress",
                "run_id": run_id,
                "data": {
                    "phase": "analyzing",
                    "processed": processed,
                    "total": total or None,
                    "issues": issues_count,
                    "entity": entity[:64],
                },
            })

        result = engine.check_file(
            proj.xml_path,
            analyzers=analyzers,
            only_translated=only_translated,
            progress=False,
            progress_callback=_on_progress,
            **extra_kwargs,
        )
        kept, suppressed = EditingService.filter_suppressed_issues(proj.xml_path, result.issues)
        if suppressed:
            result.issues = kept
            result.summary["total"] = len(kept)
            result.summary["suppressed_by_decisions"] = suppressed
        self.last_result = result
        if proj.state is not None:
            proj.state.last_run_id = run_id

        total_issues = len(result.issues)
        for offset in range(0, total_issues, _ISSUE_BATCH_SIZE):
            if self._cancel_event.is_set():
                return {"run_id": run_id, "cancelled": True, "emitted": offset, "total": total_issues}
            batch = result.issues[offset : offset + _ISSUE_BATCH_SIZE]
            self._emit({
                "event": "issues.added",
                "run_id": run_id,
                "data": {"offset": offset, "items": [self._serialize_issue(i, offset + idx) for idx, i in enumerate(batch)]},
            })
        summary_obj = result.summary
        if hasattr(summary_obj, "model_dump"):
            summary_dict = summary_obj.model_dump()
        elif hasattr(summary_obj, "to_dict"):
            summary_dict = summary_obj.to_dict()
        elif isinstance(summary_obj, dict):
            summary_dict = dict(summary_obj)
        else:
            summary_dict = {
                "total": len(result.issues),
                "by_severity": dict(getattr(summary_obj, "by_severity", {}) or {}),
                "by_category": dict(getattr(summary_obj, "by_category", {}) or {}),
                "by_analyzer": dict(getattr(summary_obj, "by_analyzer", {}) or {}),
            }
        records_checked = int(getattr(result, "records_checked", 0) or summary_dict.get("records_checked", 0) or 0)
        summary_dict.setdefault("records_checked", records_checked)

        self.last_cache_key = cache_key
        self.last_summary = summary_dict
        self._run_snapshots[run_id] = {
            "run_id": run_id,
            "profile_id": proj.profile_id,
            "analyzers": sorted(analyzers) if analyzers is not None else list(ANALYZER_ORDER),
            "keys": sorted({f"{i.record_id}|{i.rule_id}" for i in result.issues}),
            "total": len(result.issues),
        }
        try:
            self._baseline_translations = self._snapshot_translations(proj.xml_path)
        except Exception:
            pass

        self._emit({
            "event": "check.progress",
            "run_id": run_id,
            "data": {"phase": "done", "processed": records_checked, "total": records_checked},
        })
        return {"run_id": run_id, "summary": summary_dict, "cancelled": False, "cache_hit": False, "cache_key": cache_key}

    def _check_cancel(self, _params: dict[str, Any]) -> dict[str, Any]:
        self._cancel_event.set()
        return {"cancelling": True, "run_id": self.last_run_id}

    def _check_pause(self, _params: dict[str, Any]) -> dict[str, Any]:
        self._pause_event.set()
        return {"paused": True, "run_id": self.last_run_id}

    def _check_resume(self, _params: dict[str, Any]) -> dict[str, Any]:
        self._pause_event.clear()
        return {"paused": False, "run_id": self.last_run_id}

    @staticmethod
    def _serialize_issue(issue: Any, index: int) -> dict[str, Any]:
        return {
            "index": index,
            "record_id": issue.record_id,
            "rule_id": issue.rule_id,
            "severity": issue.severity.value,
            "category": issue.category.value,
            "message": issue.message,
            "original_fragment": issue.original_fragment,
            "suggestion": issue.suggestion,
        }

    # --- Issues ---
    def _issues_list(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.last_result is None:
            raise ServiceError("bad_request", "no check result; call check.start first")
        offset = max(0, int(params.get("offset", 0)))
        limit = min(500, max(1, int(params.get("limit", 50))))
        rule_filter = str(params.get("rule") or "")
        sev_filter = str(params.get("severity") or "")
        q = str(params.get("q") or "").strip().lower()
        group_by_record = bool(params.get("group_by_record", False))

        sev_rank = {"critical": 4, "error": 3, "warning": 2, "info": 1}
        by_sev: dict[str, int] = {"error": 0, "warning": 0, "info": 0}
        unique_ids: set[str] = set()
        for i in self.last_result.issues:
            unique_ids.add(i.record_id)
            s = i.severity.value
            if s in ("critical", "error"):
                by_sev["error"] += 1
            elif s == "warning":
                by_sev["warning"] += 1
            else:
                by_sev["info"] += 1

        def _matches(issue: Any) -> bool:
            if rule_filter and issue.rule_id != rule_filter:
                return False
            if sev_filter:
                sv = issue.severity.value
                if sev_filter == "error":
                    if sv not in ("critical", "error"):
                        return False
                elif sv != sev_filter:
                    return False
            if q:
                hay = " ".join((
                    issue.record_id or "",
                    issue.rule_id or "",
                    issue.message or "",
                    issue.original_fragment or "",
                    issue.original_text or "",
                    issue.translated_text or "",
                )).lower()
                if q not in hay:
                    return False
            return True

        filtered = [(idx, i) for idx, i in enumerate(self.last_result.issues) if _matches(i)]
        if group_by_record:
            grouped: dict[str, dict[str, Any]] = {}
            for idx, i in filtered:
                rid = i.record_id
                cur = grouped.get(rid)
                rank = sev_rank.get(i.severity.value, 0)
                if cur is None:
                    item = self._serialize_issue(i, idx)
                    item["issue_count"] = 1
                    item["all_rules"] = [i.rule_id]
                    item["_rank"] = rank
                    grouped[rid] = item
                else:
                    cur["issue_count"] += 1
                    if i.rule_id not in cur["all_rules"]:
                        cur["all_rules"].append(i.rule_id)
                    if rank > cur["_rank"]:
                        best = self._serialize_issue(i, idx)
                        best["issue_count"] = cur["issue_count"]
                        best["all_rules"] = cur["all_rules"]
                        best["_rank"] = rank
                        grouped[rid] = best
            rows = list(grouped.values())
            for r in rows:
                r.pop("_rank", None)
            page = rows[offset : offset + limit]
            total = len(rows)
        else:
            page = [self._serialize_issue(i, idx) for idx, i in filtered[offset : offset + limit]]
            total = len(filtered)

        return {
            "run_id": self.last_run_id,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + limit < total,
            "counts": {
                "total_signals": len(self.last_result.issues),
                "unique_records": len(unique_ids),
                "by_severity": by_sev,
            },
            "issues": page,
        }

    def _issues_get(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.last_result is None:
            raise ServiceError("bad_request", "no check result; call check.start first")
        index = int(params.get("index", -1))
        if not (0 <= index < len(self.last_result.issues)):
            raise ServiceError("not_found", f"issue index out of range: {index}")
        return {"run_id": self.last_run_id, "issue": self._serialize_issue(self.last_result.issues[index], index)}

    # --- Records, patches, history, decisions, export ---
    def _record_get(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return editor.get_record(str(params.get("record_id") or ""))

    def _record_context(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        record_id = str(params.get("record_id") or "")
        if not record_id:
            raise ServiceError("bad_request", "record_id is required")
        from mod_translation_qa.parsers.eet_parser import EetParser
        from mod_translation_qa.services.safety import is_protected_script_record

        records = list(EetParser().iter_records(proj.xml_path))
        target_idx = next((i for i, r in enumerate(records) if r.record_id == record_id), None)
        if target_idx is None:
            raise ServiceError("not_found", f"record not found: {record_id}")
        target = records[target_idx]
        ident = target.identity
        grup = str(ident.grup or "").upper()
        champ = str(ident.champ or "").upper()

        neighbors: list[dict[str, str]] = []
        for idx, label in ((target_idx - 1, "prev"), (target_idx + 1, "next")):
            if 0 <= idx < len(records):
                n = records[idx]
                neighbors.append({
                    "position": label,
                    "relation": "xml_neighbor",
                    "record_id": n.record_id,
                    "original": (n.original or "")[:180],
                    "translation": (n.translation or "")[:180],
                })

        same_original: list[dict[str, str]] = []
        if target.original:
            for r in records:
                if r.record_id == record_id:
                    continue
                if r.original == target.original:
                    same_original.append({
                        "relation": "same_original",
                        "record_id": r.record_id,
                        "translation": (r.translation or "")[:180],
                    })
                    if len(same_original) >= 8:
                        break

        dialogue_meta: dict[str, str] = {}
        if target.perso:
            dialogue_meta["speaker"] = target.perso
        if target.comment:
            dialogue_meta["comment"] = target.comment

        return {
            "record_id": record_id,
            "grup": grup,
            "champ": champ,
            "is_book": grup == "BOOK" and champ in {"DESC", "FULL"},
            "is_script": is_protected_script_record(target),
            "source": "xml_index",
            "dialogue_meta": dialogue_meta,
            "neighbors": neighbors,
            "same_original": same_original,
        }

    def _terms_search(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        query = str(params.get("query") or "").strip()
        if not query:
            raise ServiceError("bad_request", "query is required")
        limit = min(200, max(1, int(params.get("limit", 50))))
        needle = query.lower()
        from mod_translation_qa.parsers.eet_parser import EetParser

        matches: list[dict[str, str]] = []
        total = 0
        for rec in EetParser().iter_records(proj.xml_path):
            orig = rec.original or ""
            trad = rec.translation or ""
            if needle in orig.lower() or needle in trad.lower():
                total += 1
                if len(matches) < limit:
                    matches.append({
                        "record_id": rec.record_id,
                        "grup": str(rec.identity.grup or ""),
                        "champ": str(rec.identity.champ or ""),
                        "original": orig[:180],
                        "translation": trad[:180],
                    })
        return {"query": query, "total": total, "items": matches}

    def _terms_variants(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        query = str(params.get("query") or "").strip()
        if not query:
            raise ServiceError("bad_request", "query is required")
        needle = query.lower()
        from collections import Counter
        from mod_translation_qa.context.discovery import ContextDiscovery, _load_reference_pairs
        from mod_translation_qa.parsers.eet_parser import EetParser

        xml_counts: Counter[str] = Counter()
        for rec in EetParser().iter_records(proj.xml_path):
            orig = rec.original or ""
            trad = rec.translation or ""
            if needle in orig.lower() or needle in trad.lower():
                if trad:
                    xml_counts[trad[:140]] += 1

        variants: list[dict[str, Any]] = []
        ctx = ContextDiscovery().discover(proj.xml_path)
        for g in getattr(ctx, "glossary", []) or []:
            src = str(getattr(g, "source", "") or "")
            tgt = str(getattr(g, "target", "") or "")
            if needle in src.lower() or needle in tgt.lower():
                approved = bool(getattr(g, "approved", False))
                variants.append({
                    "target": tgt,
                    "source": "glossary",
                    "source_label": "Глоссарий",
                    "status": "approved" if approved else "draft",
                    "status_label": "Утверждён" if approved else "Черновик",
                    "count": 1,
                })

        bdd_raw = str(params.get("bdd_path") or "").strip()
        if bdd_raw:
            bdd_path = Path(bdd_raw)
            if bdd_path.is_file():
                for pair in _load_reference_pairs(bdd_path, "bdd_database", ctx):
                    src = str(getattr(pair, "source", "") or "")
                    tgt = str(getattr(pair, "target", "") or "")
                    if needle in src.lower() or needle in tgt.lower():
                        variants.append({
                            "target": tgt,
                            "source": "bdd_1c",
                            "source_label": "База 1С (BDD)",
                            "status": "canon",
                            "status_label": "Канон",
                            "count": 1,
                        })
                        if len(variants) >= 30:
                            break

        for text, cnt in xml_counts.most_common(20):
            variants.append({
                "target": text,
                "source": "xml",
                "source_label": "Текущий XML",
                "status": "in_mod",
                "status_label": f"В моде ({cnt})",
                "count": cnt,
            })

        return {"query": query, "variants": variants}

    def _record_validate(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, editor = self._require_project()
        record_id = str(params.get("record_id") or "")
        draft_text = params.get("draft_text")
        draft_revision = int(params.get("draft_revision", 1))
        if not record_id or not isinstance(draft_text, str):
            raise ServiceError("bad_request", "record_id and draft_text are required")
        latest = self._draft_revisions.get(record_id, 0)
        if draft_revision < latest:
            return {
                "record_id": record_id,
                "draft_revision": draft_revision,
                "stale": True,
                "scope": "draft",
                "preliminary": True,
                "issues": [],
            }
        self._draft_revisions[record_id] = draft_revision
        from mod_translation_qa.parsers.eet_parser import EetParser
        from mod_translation_qa.services.validation import validate_draft_text

        target = None
        for rec in EetParser().iter_records(proj.xml_path):
            if rec.record_id == record_id:
                target = rec
                break
        if target is None:
            raise ServiceError("not_found", f"record not found: {record_id}")
        raw_analyzers = params.get("analyzers")
        analyzers = {str(a) for a in raw_analyzers} if isinstance(raw_analyzers, list) and raw_analyzers else None
        result = validate_draft_text(
            target,
            draft_text,
            profile_id=proj.profile_id,
            analyzers=analyzers,
            draft_revision=draft_revision,
        )
        result["stale"] = False
        return result

    def _record_recheck(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        record_id = str(params.get("record_id") or "")
        if not record_id:
            raise ServiceError("bad_request", "record_id is required")
        remaining = editor.recheck_record(record_id)
        return {"record_id": record_id, "remaining_issues": remaining}

    def _patch_apply(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return editor.apply_single_edit(
            str(params.get("record_id") or ""),
            params.get("after_text"),  # type: ignore[arg-type]
            expected_text=params.get("expected_text") if isinstance(params.get("expected_text"), str) else None,
            rule_id=str(params.get("rule_id") or "desktop_fix"),
            author=str(params.get("author") or "user"),
            recheck=bool(params.get("recheck", True)),
        )

    def _patch_bulk_replace(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        raw_ids = params.get("record_ids")
        raw_excl = params.get("exclude_record_ids")
        return editor.preview_or_apply_bulk_replace(
            params.get("find"),  # type: ignore[arg-type]
            params.get("replace"),  # type: ignore[arg-type]
            case_sensitive=bool(params.get("case_sensitive", True)),
            dry_run=bool(params.get("dry_run", True)),
            scope=str(params.get("scope") or "all"),
            record_ids=raw_ids if isinstance(raw_ids, list) else None,
            exclude_record_ids=raw_excl if isinstance(raw_excl, list) else None,
            preview_sha256=str(params.get("preview_sha256") or ""),
            author=str(params.get("author") or "user"),
        )

    def _history_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return {"operations": [op.to_dict() for op in editor.operations.values()]}

    def _history_undo(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return editor.undo_operation(str(params.get("op_id") or ""))

    def _decision_save(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return editor.record_decision(
            str(params.get("record_id") or ""),
            str(params.get("rule_id") or ""),
            scope=str(params.get("scope") or "record"),
            scope_key=str(params.get("scope_key") or ""),
            reason=str(params.get("reason") or "rejected_in_desktop"),
            verdict=str(params.get("verdict") or "false_positive"),
        )

    def _decisions_export(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, editor = self._require_project()
        out_raw = str(params.get("output_path") or "").strip()
        if not out_raw:
            raise ServiceError("bad_request", "output_path is required")
        from datetime import datetime, timezone
        from mod_translation_qa.services.safety import sha256_file
        from mod_translation_qa.storage.decisions import DecisionStore

        items = [
            d.to_dict()
            for d in DecisionStore(editor.decisions_path)._load_all()
            if d.mod_scope == proj.xml_path.stem
        ]
        payload = {
            "schema_version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "mod_scope": proj.xml_path.stem,
            "profile_id": proj.profile_id,
            "file_sha256": sha256_file(proj.xml_path),
            "decisions": items,
        }
        out_path = Path(out_raw)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"output_path": str(out_path), "count": len(items), "schema_version": "1.0"}

    def _report_export(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.last_result is None:
            raise ServiceError("bad_request", "no check result to export; call check.start first")
        fmt = str(params.get("format") or "json").lower()
        out_path = Path(str(params.get("output_path") or ""))
        if not str(out_path):
            raise ServiceError("bad_request", "output_path is required")
        if fmt == "html":
            saved = write_html_report(self.last_result, out_path)
        elif fmt == "json":
            saved = write_json_report(self.last_result, out_path)
        elif fmt == "csv":
            import csv

            def _csv_safe(val: Any) -> str:
                s = "" if val is None else str(val)
                if s and s[0] in ("=", "+", "-", "@"):
                    return "'" + s
                return s

            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["severity", "category", "analyzer", "rule_id", "record_id", "message", "original_fragment", "suggestion"])
                for i in self.last_result.issues:
                    writer.writerow([
                        _csv_safe(i.severity.value),
                        _csv_safe(i.category.value),
                        _csv_safe(i.analyzer),
                        _csv_safe(i.rule_id),
                        _csv_safe(i.record_id),
                        _csv_safe(i.message),
                        _csv_safe(i.original_fragment),
                        _csv_safe(i.suggestion or ""),
                    ])
            saved = out_path
        else:
            raise ServiceError("bad_request", f"unsupported export format: {fmt}")
        return {"format": fmt, "output_path": str(saved), "run_id": self.last_run_id}

    def _report_import_json(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, _editor = self._require_project()
        raw_path = str(params.get("report_path") or "").strip()
        if not raw_path:
            raise ServiceError("bad_request", "report_path is required")
        rp = Path(raw_path)
        if not rp.is_file():
            raise ServiceError("not_found", f"report JSON not found: {rp}")
        from mod_translation_qa.core.models import (
            Issue,
            IssueCategory,
            QaRunResult,
            Severity,
        )
        from mod_translation_qa.services.safety import sha256_file

        try:
            data = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ServiceError("bad_request", f"invalid report JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ServiceError("bad_request", "report JSON must be an object")

        issues: list[Issue] = []
        for raw in data.get("issues") or []:
            if not isinstance(raw, dict):
                continue
            try:
                sev = Severity(str(raw.get("severity") or "info"))
            except ValueError:
                sev = Severity.INFO
            try:
                cat = IssueCategory(str(raw.get("category") or "technical"))
            except ValueError:
                cat = IssueCategory.TECHNICAL
            issues.append(Issue(
                record_id=str(raw.get("record_id") or ""),
                record_uid=str(raw.get("record_uid") or raw.get("record_id") or ""),
                record_ordinal=int(raw.get("record_ordinal") or 0),
                analyzer=str(raw.get("analyzer") or "imported"),
                rule_id=str(raw.get("rule_id") or "imported"),
                severity=sev,
                category=cat,
                message=str(raw.get("message") or ""),
                original_text=str(raw.get("original_text") or ""),
                translated_text=str(raw.get("translated_text") or ""),
                original_fragment=str(raw.get("original_fragment") or ""),
                suggestion=raw.get("suggestion"),
            ))

        run_id = str(data.get("run_id") or f"imp_{uuid.uuid4().hex[:10]}")
        report_sha = str(data.get("file_sha256") or "")
        current_sha = sha256_file(proj.xml_path) if proj.xml_path.is_file() else ""
        stale = bool(report_sha and current_sha and report_sha != current_sha)
        summary = data.get("summary")
        if not isinstance(summary, dict):
            summary = {"total": len(issues), "records_checked": 0}
        summary.setdefault("total", len(issues))

        self.last_run_id = run_id
        self.last_summary = summary
        if "schema_version" in data:
            try:
                self.last_result = QaRunResult.model_validate(data)
            except Exception:
                self.last_result = None
        else:
            self.last_result = None
        if self.last_result is None:
            from types import SimpleNamespace

            self.last_result = SimpleNamespace(  # type: ignore[assignment]
                run_id=run_id,
                profile_id=str(data.get("profile_id") or proj.profile_id),
                file_path=str(proj.xml_path),
                file_sha256=report_sha,
                records_checked=int(summary.get("records_checked", 0) or 0),
                issues=issues,
                summary=summary,
                analyzers_run=tuple(data.get("analyzers") or ()),
            )
        self._run_snapshots[run_id] = {
            "run_id": run_id,
            "profile_id": self.last_result.profile_id,
            "analyzers": list(data.get("analyzers") or []),
            "keys": sorted({f"{i.record_id}|{i.rule_id}" for i in issues}),
            "total": len(issues),
        }
        return {
            "run_id": run_id,
            "summary": summary,
            "report_sha256": report_sha,
            "current_sha256": current_sha,
            "stale": stale,
            "imported_issues": len(issues),
        }

    def _runs_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "runs": [
                {
                    "run_id": s["run_id"],
                    "profile_id": s["profile_id"],
                    "total": s["total"],
                    "analyzers": s["analyzers"],
                }
                for s in self._run_snapshots.values()
            ]
        }

    def _runs_compare(self, params: dict[str, Any]) -> dict[str, Any]:
        old_id = str(params.get("old_run_id") or "")
        new_id = str(params.get("new_run_id") or "")
        old_snap = self._run_snapshots.get(old_id)
        new_snap = self._run_snapshots.get(new_id)
        if old_snap is None or new_snap is None:
            raise ServiceError("not_found", "one or both run_id snapshots not found")
        old_set = set(old_snap["keys"])
        new_set = set(new_snap["keys"])
        added = sorted(new_set - old_set)
        resolved = sorted(old_set - new_set)
        remaining = sorted(old_set & new_set)
        return {
            "old_run_id": old_id,
            "new_run_id": new_id,
            "old_profile": old_snap["profile_id"],
            "new_profile": new_snap["profile_id"],
            "old_analyzers": old_snap["analyzers"],
            "new_analyzers": new_snap["analyzers"],
            "new_count": len(added),
            "resolved_count": len(resolved),
            "remaining_count": len(remaining),
            "new_samples": added[:10],
            "resolved_samples": resolved[:10],
        }
