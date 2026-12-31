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
from mod_translation_qa.worker.handlers import (
    analyzers_list as _h_analyzers_list,
    engine_health as _h_engine_health,
    engine_info as _h_engine_info,
    export_decisions_json as _h_export_decisions_json,
    export_report as _h_export_report,
    open_drafts_db as _h_open_drafts_db,
    open_history_db as _h_open_history_db,
    profiles_list as _h_profiles_list,
    project_inspect as _h_project_inspect,
    project_sqlite_path as _h_project_sqlite_path,
    rules_catalog as _h_rules_catalog,
    runs_compare as _h_runs_compare,
    runs_list as _h_runs_list,
    serialize_issue as _h_serialize_issue,
)
from mod_translation_qa.worker.protocol import (
    ISSUE_BATCH_SIZE as _ISSUE_BATCH_SIZE,
    MAX_LINE_BYTES,
    PROTOCOL_VERSION,
    format_jsonl,
)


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
        self._xml_revision: int = 0
        self._result_stale: bool = False
        self._last_result_validation_errors: list[str] = []
        self._dirty_record_ids: set[str] = set()
        self._methods: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "engine.info": self._engine_info,
            "engine.health": self._engine_health,
            "profiles.list": self._profiles_list,
            "bdd.list": self._bdd_list,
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
            "draft.save": self._draft_save,
            "draft.list": self._draft_list,
            "draft.delete": self._draft_delete,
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
            "release.preflight": self._release_preflight,
        }

    def _emit(self, payload: dict[str, Any]) -> None:
        line = format_jsonl(payload)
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

    def _require_writable_project(self) -> tuple[ProjectService, EditingService]:
        proj, editor = self._require_project()
        if proj.read_only or editor.read_only:
            raise ServiceError("forbidden", "project is opened in read-only mode")
        return proj, editor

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
        self.last_run_id = ""
        self.last_cache_key = ""
        self.last_summary = {}
        self._last_result_validation_errors = []
        self._baseline_translations = {}
        self._run_snapshots = {}
        self._draft_revisions = {}
        self._xml_revision = 0
        self._result_stale = False
        self._dirty_record_ids = set()

    # --- Engine metadata ---
    def _engine_info(self, params: dict[str, Any]) -> dict[str, Any]:
        return _h_engine_info(params, list(self._methods.keys()))

    def _engine_health(self, _params: dict[str, Any]) -> dict[str, Any]:
        return _h_engine_health(
            project_open=self.project is not None,
            has_result=self.last_result is not None,
            run_id=self.last_run_id,
        )

    def _profiles_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return _h_profiles_list()

    def _analyzers_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return _h_analyzers_list()

    def _rules_catalog(self, _params: dict[str, Any]) -> dict[str, Any]:
        return _h_rules_catalog()

    # --- Project lifecycle ---
    def _bdd_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        """List built-in game BDD databases under `<root>/data/<game>/`."""
        labels = {
            "skyrim": "Skyrim",
            "fallout4": "Fallout 4",
            "fallout3": "Fallout 3",
            "vegas": "Fallout: New Vegas",
            "oblivion": "Oblivion",
            "morrowind": "Morrowind",
        }
        order = ["skyrim", "fallout4", "fallout3", "vegas", "oblivion", "morrowind"]
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidates = [
                exe_dir / "data",
                exe_dir.parent / "data",
                Path.cwd() / "data",
            ]
        else:
            repo_root = Path(__file__).resolve().parents[3]
            candidates = [
                repo_root / "data",
                Path.cwd() / "data",
            ]
        data_root = next((p for p in candidates if p.is_dir()), None)
        items: list[dict[str, Any]] = []
        if data_root is not None:
            for gid in order:
                gdir = data_root / gid
                if not gdir.is_dir():
                    continue
                gz = sorted(gdir.glob("*.xml.gz"))
                sq = gdir / "bdd.sqlite"
                chosen = gz[0] if gz else (sq if sq.is_file() else None)
                if chosen is None:
                    continue
                items.append({
                    "game": gid,
                    "label": labels.get(gid, gid),
                    "path": str(chosen.resolve()),
                    "file_name": chosen.name,
                    "unpacked": sq.is_file() and sq.stat().st_size > 0,
                    "size_bytes": chosen.stat().st_size,
                })
        return {"databases": items, "data_root": str(data_root) if data_root else ""}

    def _project_inspect(self, params: dict[str, Any]) -> dict[str, Any]:
        return _h_project_inspect(params)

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
        self._close_resources()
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
        try:
            self._load_history_from_db()
        except Exception:
            pass
        return {"project": state.to_dict()}

    def _snapshot_translations(self, xml_path: Path) -> dict[str, str]:
        """Fingerprint ORIGINAL, TRADUIT, and key metadata per record (AUD-12)."""
        from mod_translation_qa.core.models import sha256_text
        from mod_translation_qa.parsers.eet_parser import EetParser

        out: dict[str, str] = {}
        for rec in EetParser().iter_records(xml_path):
            meta = "|".join((
                str(getattr(rec, "grup", "") or ""),
                str(getattr(rec, "champ", "") or ""),
                str(getattr(rec, "status", "") or ""),
                str(getattr(rec, "edid", "") or ""),
                str(getattr(rec, "form_id", "") or ""),
            ))
            payload = f"{rec.original or ''}\x1f{rec.translation or ''}\x1f{meta}"
            out[rec.record_id] = sha256_text(payload)
        return out

    def _project_sqlite_path(self) -> Path:
        proj, _editor = self._require_project()
        raw_db = getattr(proj, "db_path", None)
        return _h_project_sqlite_path(proj.xml_path, Path(raw_db) if raw_db else None)

    def _history_db_conn(self) -> Any:
        proj, _editor = self._require_project()
        return _h_open_history_db(self._project_sqlite_path()), str(proj.xml_path.resolve())

    def _persist_history_op(self, op_id: str) -> None:
        _proj, editor = self._require_project()
        op = editor.operations.get(op_id)
        if op is None:
            return
        conn, pkey = self._history_db_conn()
        try:
            conn.execute(
                """INSERT INTO desktop_history(project_key, op_id, kind, edits_json, backup_path, journal_path, timestamp, author, undone)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(project_key, op_id) DO UPDATE SET undone=excluded.undone""",
                (
                    pkey,
                    op.op_id,
                    op.kind,
                    json.dumps(op.edits, ensure_ascii=False),
                    op.backup_path,
                    op.journal_path,
                    op.timestamp,
                    op.author,
                    1 if op.undone else 0,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _load_history_from_db(self) -> None:
        from mod_translation_qa.services.models import EditOperation

        _proj, editor = self._require_project()
        conn, pkey = self._history_db_conn()
        try:
            rows = conn.execute(
                "SELECT op_id, kind, edits_json, backup_path, journal_path, timestamp, author, undone "
                "FROM desktop_history WHERE project_key=? ORDER BY timestamp ASC",
                (pkey,),
            ).fetchall()
        finally:
            conn.close()
        for r in rows:
            if r[0] not in editor.operations:
                editor.operations[r[0]] = EditOperation(
                    op_id=r[0],
                    kind=r[1],
                    edits=json.loads(r[2]),
                    backup_path=r[3],
                    journal_path=r[4],
                    timestamp=r[5],
                    author=r[6],
                    undone=bool(r[7]),
                )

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
        proj, editor = self._require_project()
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
            run_cfg = getattr(editor, "_run_config", None) or {}
            cfg = QaConfig(language_tool=bool(run_cfg.get("language_tool", False)))
            engine = QAEngine(proj.profile_id, cfg)
            check_kwargs: dict[str, Any] = {
                "record_ids": to_recheck,
                "only_translated": bool(run_cfg.get("only_translated", False)),
                "progress": False,
            }
            if run_cfg.get("analyzers") is not None:
                check_kwargs["analyzers"] = set(run_cfg["analyzers"])
            if run_cfg.get("context") is not None:
                check_kwargs["context"] = run_cfg["context"]
            fresh = engine.check_file(proj.xml_path, **check_kwargs)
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
        self._recompute_summary()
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

        # Distinguish None (profile default), [] (explicit empty -> reject), and list (AUD-15)
        raw_analyzers = params.get("analyzers")
        if raw_analyzers is None:
            analyzers: set[str] | None = None
        elif isinstance(raw_analyzers, list):
            if len(raw_analyzers) == 0:
                raise ServiceError("bad_request", "Не выбран ни один анализатор (analyzers=[]).")
            analyzers = {str(a) for a in raw_analyzers}
            unknown = sorted(analyzers - set(ANALYZER_ORDER))
            if unknown:
                raise ServiceError(
                    "bad_request",
                    f"Неизвестные анализаторы: {', '.join(unknown)}. Доступны: {', '.join(ANALYZER_ORDER)}",
                )
        else:
            raise ServiceError("bad_request", "analyzers должен быть списком или null")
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

        decisions_sha = ""
        if _editor.decisions_path.is_file():
            decisions_sha = sha256_file(_editor.decisions_path)
        context_digest = ""
        try:
            from mod_translation_qa.context.discovery import ContextDiscovery

            ctx_preview = ContextDiscovery().discover(proj.xml_path)
            if ctx_preview.files:
                context_digest = "|".join(
                    sorted(f"{f.kind}:{f.file_name}:{f.sha256}" for f in ctx_preview.files)
                )
        except Exception:
            context_digest = ""
        settings_payload: dict[str, Any] = {
            "only_translated": only_translated,
            "language_tool": language_tool,
        }
        if decisions_sha:
            settings_payload["decisions_sha256"] = decisions_sha
        if context_digest:
            settings_payload["context_digest"] = context_digest

        cache_key = cache_key_for_run(
            profile_id=proj.profile_id,
            file_sha256=file_sha,
            analyzers=analyzers if analyzers is not None else ANALYZER_ORDER,
            bdd_sha256=bdd_sha,
            settings=settings_payload,
        )
        if not force_rerun and not self._result_stale and self.last_result is not None and self.last_cache_key == cache_key:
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
        import os

        db_path_opt = self._project_sqlite_path()
        workers = min(4, max(1, (os.cpu_count() or 1) // 2 or 1))
        cfg = QaConfig(
            language_tool=language_tool,
            db_path=db_path_opt,
            analyzer_workers=workers,
        )
        engine = QAEngine(proj.profile_id, cfg)
        extra_kwargs: dict[str, Any] = {}
        if bdd_obj is not None:
            from mod_translation_qa.context.discovery import ContextDiscovery, _load_reference_pairs
            ctx = ContextDiscovery().discover(proj.xml_path)
            ctx.reference_pairs.extend(_load_reference_pairs(bdd_obj, "bdd_database", ctx))
            extra_kwargs["context"] = ctx

        # Preserve run configuration snapshot for all rechecks (AUD-03)
        if self.editor is not None:
            self.editor.configure_recheck(
                analyzers=analyzers,
                language_tool=language_tool,
                only_translated=only_translated,
                context=extra_kwargs.get("context"),
                bdd_path=str(bdd_obj) if bdd_obj is not None else "",
            )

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

        # Stream row-local issues live in bounded batches during check_file (AUD-09)
        stream_buf: list[dict[str, Any]] = []
        stream_emitted = 0
        emitted_issue_ids: set[str] = set()

        # Preload active false_positive decisions once for live suppression filtering (XSK-23)
        saved_decisions: list[Any] = []
        if _editor.decisions_path.is_file():
            try:
                from mod_translation_qa.storage.decisions import DecisionStore

                saved_decisions = [
                    d for d in DecisionStore(_editor.decisions_path)._load_all()
                    if d.mod_scope == proj.xml_path.stem and d.verdict == "false_positive"
                ]
            except Exception:
                saved_decisions = []

        def _is_suppressed_live(issue: Any) -> bool:
            if not saved_decisions:
                return False
            from mod_translation_qa.core.models import sha256_text

            for d in saved_decisions:
                if d.rule_id != issue.rule_id:
                    continue
                if d.scope == "project":
                    return True
                if d.record_uid == issue.record_id:
                    if not d.translation_sha256 or d.translation_sha256 == sha256_text(issue.translated_text or ""):
                        return True
            return False

        def _flush_stream() -> None:
            nonlocal stream_emitted
            if not stream_buf:
                return
            self._emit({
                "event": "issues.added",
                "run_id": run_id,
                "data": {"offset": stream_emitted, "items": list(stream_buf), "live": True},
            })
            stream_emitted += len(stream_buf)
            stream_buf.clear()

        def _on_issue(issue: Any) -> None:
            if _is_suppressed_live(issue):
                return
            issue_id = getattr(issue, "issue_id", None)
            if issue_id:
                emitted_issue_ids.add(issue_id)
            stream_buf.append(self._serialize_issue(issue, stream_emitted + len(stream_buf)))
            if len(stream_buf) >= _ISSUE_BATCH_SIZE:
                _flush_stream()

        result = engine.check_file(
            proj.xml_path,
            analyzers=analyzers,
            only_translated=only_translated,
            progress=False,
            progress_callback=_on_progress,
            issue_callback=_on_issue,
            cancel_event=self._cancel_event,
            pause_event=self._pause_event,
            **extra_kwargs,
        )
        _flush_stream()
        if self._cancel_event.is_set():
            self._emit({"event": "check.progress", "run_id": run_id, "data": {"phase": "cancelled"}})
            return {"run_id": run_id, "cancelled": True, "emitted": stream_emitted, "total": len(result.issues)}
        kept, suppressed = EditingService.filter_suppressed_issues(proj.xml_path, result.issues)
        if suppressed:
            result.issues = kept
            result.summary["total"] = len(kept)
            result.summary["suppressed_by_decisions"] = suppressed
        self.last_result = result
        self._last_result_validation_errors = []
        self._result_stale = False
        self._dirty_record_ids.clear()
        if proj.state is not None:
            proj.state.last_run_id = run_id

        total_issues = len(result.issues)
        if stream_emitted == 0:
            for offset in range(0, total_issues, _ISSUE_BATCH_SIZE):
                if self._cancel_event.is_set():
                    self._emit({"event": "check.progress", "run_id": run_id, "data": {"phase": "cancelled"}})
                    return {"run_id": run_id, "cancelled": True, "emitted": offset, "total": total_issues}
                batch = result.issues[offset : offset + _ISSUE_BATCH_SIZE]
                self._emit({
                    "event": "issues.added",
                    "run_id": run_id,
                    "data": {"offset": offset, "items": [self._serialize_issue(i, offset + idx) for idx, i in enumerate(batch)]},
                })
        else:
            extra_issues = [
                (idx, i) for idx, i in enumerate(result.issues)
                if getattr(i, "issue_id", None) not in emitted_issue_ids
            ]
            for start in range(0, len(extra_issues), _ISSUE_BATCH_SIZE):
                chunk = extra_issues[start : start + _ISSUE_BATCH_SIZE]
                self._emit({
                    "event": "issues.added",
                    "run_id": run_id,
                    "data": {
                        "offset": stream_emitted + start,
                        "items": [self._serialize_issue(i, idx) for idx, i in chunk],
                        "live": False,
                    },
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

    def _serialize_issue(self, issue: Any, index: int, *, include_agent_issue_id: bool = False) -> dict[str, Any]:
        serialized = _h_serialize_issue(issue, index)
        if include_agent_issue_id:
            file_sha256 = str(getattr(self.last_result, "file_sha256", "") or "")
            if file_sha256:
                try:
                    from mod_translation_qa.agent_api import agent_issue_id

                    serialized["agent_issue_id"] = agent_issue_id(issue, file_sha256)
                except (AttributeError, TypeError, ValueError):
                    serialized["agent_issue_id"] = ""
        return serialized

    # --- Issues ---
    def _issues_list(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.last_result is None:
            raise ServiceError("bad_request", "no check result; call check.start first")
        offset = max(0, int(params.get("offset", 0)))
        limit = min(500, max(1, int(params.get("limit", 50))))
        rule_filter = str(params.get("rule") or "")
        sev_filter = str(params.get("severity") or "")
        q = str(params.get("q") or "").strip().lower()
        issue_id_filter = str(params.get("issue_id") or "").strip()
        group_by_record = bool(params.get("group_by_record", False))
        raw_only_ids = params.get("only_record_ids")
        only_ids = {str(x) for x in raw_only_ids} if isinstance(raw_only_ids, list) else None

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
            if only_ids is not None and issue.record_id not in only_ids:
                return False
            if issue_id_filter:
                issue_ids = {str(getattr(issue, "issue_id", "") or "")}
                file_sha256 = str(getattr(self.last_result, "file_sha256", "") or "")
                if file_sha256:
                    try:
                        from mod_translation_qa.agent_api import agent_issue_id

                        issue_ids.add(agent_issue_id(issue, file_sha256))
                    except (AttributeError, TypeError, ValueError):
                        pass
                if issue_id_filter not in issue_ids:
                    return False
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
                    item = self._serialize_issue(i, idx, include_agent_issue_id=True)
                    item["issue_count"] = 1
                    item["all_rules"] = [i.rule_id]
                    item["_rank"] = rank
                    grouped[rid] = item
                else:
                    cur["issue_count"] += 1
                    if i.rule_id not in cur["all_rules"]:
                        cur["all_rules"].append(i.rule_id)
                    if rank > cur["_rank"]:
                        best = self._serialize_issue(i, idx, include_agent_issue_id=True)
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
            page = [
                self._serialize_issue(i, idx, include_agent_issue_id=True)
                for idx, i in filtered[offset : offset + limit]
            ]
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
            if not bdd_path.is_file():
                raise ServiceError("not_found", f"BDD database not found: {bdd_path}")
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
        # Distinguish None (profile default), [] (explicit empty -> reject), and list (AUD-15)
        raw_analyzers = params.get("analyzers")
        if raw_analyzers is None:
            analyzers: set[str] | None = None
        elif isinstance(raw_analyzers, list):
            if len(raw_analyzers) == 0:
                raise ServiceError("bad_request", "Не выбран ни один анализатор (analyzers=[]).")
            analyzers = {str(a) for a in raw_analyzers}
            unknown = sorted(analyzers - set(ANALYZER_ORDER))
            if unknown:
                raise ServiceError(
                    "bad_request",
                    f"Неизвестные анализаторы: {', '.join(unknown)}. Доступны: {', '.join(ANALYZER_ORDER)}",
                )
        else:
            raise ServiceError("bad_request", "analyzers должен быть списком или null")
        result = validate_draft_text(
            target,
            draft_text,
            profile_id=proj.profile_id,
            analyzers=analyzers,
            draft_revision=draft_revision,
        )
        result["stale"] = False
        return result

    def _recompute_summary(self) -> None:
        if self.last_result is None:
            return
        by_sev: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        by_an: dict[str, int] = {}
        for i in self.last_result.issues:
            sv = i.severity.value if hasattr(i.severity, "value") else str(i.severity)
            ct = i.category.value if hasattr(i.category, "value") else str(i.category)
            an = str(getattr(i, "analyzer", "") or "")
            by_sev[sv] = by_sev.get(sv, 0) + 1
            by_cat[ct] = by_cat.get(ct, 0) + 1
            if an:
                by_an[an] = by_an.get(an, 0) + 1
        records_checked = int(
            (self.last_summary or {}).get("records_checked", 0)
            or getattr(self.last_result, "records_checked", 0)
            or 0
        )
        summary_dict = {
            "total": len(self.last_result.issues),
            "by_severity": by_sev,
            "by_category": by_cat,
            "by_analyzer": by_an,
            "records_checked": records_checked,
            "stale": self._result_stale,
            "revision": self._xml_revision,
        }
        if isinstance(getattr(self.last_result, "summary", None), dict):
            self.last_result.summary.update(summary_dict)
        self.last_summary = summary_dict

    def _draft_db_conn(self) -> Any:
        proj, _editor = self._require_project()
        return _h_open_drafts_db(self._project_sqlite_path()), str(proj.xml_path.resolve())

    def _draft_save(self, params: dict[str, Any]) -> dict[str, Any]:
        from datetime import datetime, timezone

        record_id = str(params.get("record_id") or "")
        if not record_id:
            raise ServiceError("bad_request", "record_id is required")
        base_text = str(params.get("base_text") or "")
        draft_text = str(params.get("draft_text") or "")
        revision = int(params.get("revision") or 1)
        now = datetime.now(timezone.utc).isoformat()
        conn, pkey = self._draft_db_conn()
        try:
            if draft_text == base_text:
                conn.execute("DELETE FROM desktop_drafts WHERE project_key=? AND record_id=?", (pkey, record_id))
                conn.commit()
                return {"ok": True, "record_id": record_id, "deleted": True}
            conn.execute(
                """INSERT INTO desktop_drafts(project_key, record_id, base_text, draft_text, revision, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(project_key, record_id) DO UPDATE SET
                     base_text=excluded.base_text,
                     draft_text=excluded.draft_text,
                     revision=excluded.revision,
                     updated_at=excluded.updated_at""",
                (pkey, record_id, base_text, draft_text, revision, now),
            )
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "record_id": record_id, "revision": revision, "updated_at": now}

    def _draft_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        conn, pkey = self._draft_db_conn()
        try:
            rows = conn.execute(
                "SELECT record_id, base_text, draft_text, revision, updated_at FROM desktop_drafts WHERE project_key=?",
                (pkey,),
            ).fetchall()
        finally:
            conn.close()
        return {
            "drafts": [
                {
                    "record_id": r[0],
                    "base_text": r[1],
                    "draft_text": r[2],
                    "revision": r[3],
                    "updated_at": r[4],
                }
                for r in rows
            ]
        }

    def _draft_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        record_id = str(params.get("record_id") or "")
        if not record_id:
            raise ServiceError("bad_request", "record_id is required")
        conn, pkey = self._draft_db_conn()
        try:
            conn.execute("DELETE FROM desktop_drafts WHERE project_key=? AND record_id=?", (pkey, record_id))
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "record_id": record_id}

    @staticmethod
    def _issue_from_raw(record_id: str, raw: dict[str, Any]) -> Any:
        from mod_translation_qa.core.models import Issue, IssueCategory, Severity

        return Issue(
            record_id=record_id,
            record_uid=str(raw.get("record_uid") or record_id),
            record_ordinal=int(raw.get("record_ordinal") or 0),
            rule_id=raw.get("rule_id", "unknown"),
            severity=Severity(raw.get("severity", "warning")),
            category=IssueCategory(raw.get("category", "technical")),
            analyzer=str(raw.get("analyzer") or "recheck"),
            message=raw.get("message", ""),
            original_text=str(raw.get("original_text") or ""),
            translated_text=str(raw.get("translated_text") or ""),
            original_fragment=str(raw.get("original_fragment") or ""),
            suggestion=raw.get("suggestion"),
            confidence=float(raw.get("confidence", 0.5) if raw.get("confidence") is not None else 0.5),
            source=str(raw.get("source") or ""),
            evidence=list(raw.get("evidence") or []),
            context=dict(raw.get("context") or {}),
        )

    def _plan_recheck(
        self,
        change_kind: str,
        changed_record_ids: set[str],
        *,
        dependent_record_ids: set[str] | None = None,
        affected_analyzers: set[str] | None = None,
    ):
        """Delegate incremental recheck scope planning to core QA-B04 planner (QA-FIX-02)."""
        from mod_translation_qa.core.incremental_plan import plan_incremental_recheck

        return plan_incremental_recheck(
            change_kind,  # type: ignore[arg-type]
            changed_record_ids=changed_record_ids,
            dependent_record_ids=dependent_record_ids,
            affected_analyzers=affected_analyzers,
        )

    def _record_recheck(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, editor = self._require_project()
        record_id = str(params.get("record_id") or "")
        if not record_id:
            raise ServiceError("bad_request", "record_id is required")
        detail = editor.recheck_record_detailed(record_id)
        if detail["verification_complete"] and self.last_result is not None:
            # Refresh this record in last_result so stats/exports stay accurate (AUD-04)
            from mod_translation_qa.services.safety import sha256_file

            kept = [i for i in self.last_result.issues if i.record_id != record_id]
            for raw in detail["remaining_issues"] or []:
                kept.append(self._issue_from_raw(record_id, raw))
            self.last_result.issues = kept
            self.last_result.file_sha256 = sha256_file(proj.xml_path)
            self.last_cache_key = ""
            self._dirty_record_ids.discard(record_id)
            self._result_stale = bool(self._dirty_record_ids) or bool(self._result_stale)
            self._recompute_summary()
        return {"record_id": record_id, **detail}

    def _patch_apply(self, params: dict[str, Any]) -> dict[str, Any]:
        proj, editor = self._require_writable_project()
        record_id = str(params.get("record_id") or "")
        res = editor.apply_single_edit(
            record_id,
            params.get("after_text"),  # type: ignore[arg-type]
            expected_text=params.get("expected_text") if isinstance(params.get("expected_text"), str) else None,
            rule_id=str(params.get("rule_id") or "desktop_fix"),
            author=str(params.get("author") or "user"),
            recheck=bool(params.get("recheck", True)),
        )
        if not res.get("unchanged"):
            self._xml_revision += 1
            self.last_cache_key = ""
            if self.last_result is not None:
                if res.get("verification_complete"):
                    kept = [i for i in self.last_result.issues if i.record_id != record_id]
                    for raw in res.get("remaining_issues") or []:
                        kept.append(self._issue_from_raw(record_id, raw))
                    self.last_result.issues = kept
                    self.last_result.file_sha256 = res.get("sha256", "")
                    self._dirty_record_ids.discard(record_id)
                    self._result_stale = bool(self._dirty_record_ids) or bool(self._result_stale)
                else:
                    self._dirty_record_ids.add(record_id)
                    self._result_stale = True
                self._recompute_summary()
            # Clear saved draft for this record once applied (AUD-05)
            try:
                self._draft_delete({"record_id": record_id})
            except Exception:
                pass
            # Persist operation in SQLite history (AUD-13)
            if res.get("op_id"):
                try:
                    self._persist_history_op(str(res["op_id"]))
                except Exception:
                    pass
        res["revision"] = self._xml_revision
        res["stale"] = self._result_stale
        return res

    def _patch_bulk_replace(self, params: dict[str, Any]) -> dict[str, Any]:
        dry_run = bool(params.get("dry_run", True))
        _proj, editor = self._require_project() if dry_run else self._require_writable_project()
        raw_ids = params.get("record_ids")
        raw_excl = params.get("exclude_record_ids")
        res = editor.preview_or_apply_bulk_replace(
            params.get("find"),  # type: ignore[arg-type]
            params.get("replace"),  # type: ignore[arg-type]
            case_sensitive=bool(params.get("case_sensitive", True)),
            dry_run=dry_run,
            scope=str(params.get("scope") or "all"),
            record_ids=raw_ids if isinstance(raw_ids, list) else None,
            exclude_record_ids=raw_excl if isinstance(raw_excl, list) else None,
            preview_sha256=str(params.get("preview_sha256") or ""),
            preview_id=str(params.get("preview_id") or ""),
            author=str(params.get("author") or "user"),
        )
        if not res.get("dry_run") and res.get("applied_records", 0) > 0:
            self._xml_revision += 1
            self._result_stale = True
            self._recompute_summary()
            if res.get("op_id"):
                try:
                    self._persist_history_op(str(res["op_id"]))
                except Exception:
                    pass
        res["revision"] = self._xml_revision
        res["stale"] = self._result_stale
        return res

    def _history_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_project()
        return {"operations": [op.to_dict() for op in editor.operations.values()]}

    def _history_undo(self, params: dict[str, Any]) -> dict[str, Any]:
        _proj, editor = self._require_writable_project()
        res = editor.undo_operation(str(params.get("op_id") or ""))
        self._xml_revision += 1
        self._result_stale = True
        self._recompute_summary()
        try:
            self._persist_history_op(str(res.get("op_id") or ""))
        except Exception:
            pass
        res["revision"] = self._xml_revision
        res["stale"] = self._result_stale
        return res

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
        return _h_export_decisions_json(
            decisions_path=editor.decisions_path,
            xml_path=proj.xml_path,
            profile_id=proj.profile_id,
            out_path=Path(out_raw),
        )

    def _check_result_staleness(self) -> tuple[bool, str]:
        """Single source of truth for snapshot staleness across export and release.preflight (AUD2-04)."""
        if self.last_result is None or self.project is None:
            return True, ""
        from mod_translation_qa.services.safety import sha256_file

        if not self.project.xml_path.is_file():
            return True, ""
        current_sha = sha256_file(self.project.xml_path)
        result_sha = str(getattr(self.last_result, "file_sha256", "") or "")
        if not result_sha:
            return True, current_sha
        is_stale = bool(self._result_stale) or (result_sha != current_sha)
        return is_stale, current_sha

    def _report_export(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.last_result is None:
            raise ServiceError("bad_request", "no check result to export; call check.start first")
        stale, _current_sha = self._check_result_staleness()
        self._result_stale = stale
        require_fresh = bool(params.get("require_fresh", False))
        if require_fresh and stale:
            raise ServiceError(
                "conflict",
                "Снимок результатов устарел после изменений XML. Перепроверьте файл перед экспортом актуального отчёта.",
            )
        fmt = str(params.get("format") or "json").lower()
        out_path = Path(str(params.get("output_path") or ""))
        if not str(out_path):
            raise ServiceError("bad_request", "output_path is required")
        saved = _h_export_report(self.last_result, fmt, out_path)
        return {
            "format": fmt,
            "output_path": str(saved),
            "run_id": self.last_run_id,
            "stale": self._result_stale,
            "revision": self._xml_revision,
        }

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

        report_sha = str(data.get("file_sha256") or "")
        current_sha = sha256_file(proj.xml_path) if proj.xml_path.is_file() else ""
        if not report_sha or not current_sha or report_sha != current_sha:
            raise ServiceError(
                "conflict",
                "Отчёт не соответствует содержимому открытого XML. Файл сохранён без изменений, выполните повторную проверку.",
            )

        schema_version = str(data.get("schema_version") or "")
        validation_errors: list[str] = []
        if not schema_version:
            validation_errors.append("schema_version_missing")
        elif schema_version != "1.0":
            validation_errors.append("schema_version_unsupported")
        issues: list[Issue] = []
        raw_issues = data.get("issues")
        if not isinstance(raw_issues, list):
            validation_errors.append("issues_invalid")
            raw_issues = []
        issue_ids_missing = sum(
            1 for raw in raw_issues
            if isinstance(raw, dict) and not str(raw.get("issue_id") or "").strip()
        )
        for raw in raw_issues:
            if not isinstance(raw, dict):
                validation_errors.append("issue_schema_invalid")
                continue
            try:
                sev = Severity(str(raw.get("severity") or "info"))
            except ValueError:
                sev = Severity.INFO
            try:
                cat = IssueCategory(str(raw.get("category") or "technical"))
            except ValueError:
                cat = IssueCategory.TECHNICAL
            try:
                issues.append(Issue(
                    issue_id=str(raw.get("issue_id") or ""),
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
            except Exception:
                validation_errors.append("issue_schema_invalid")

        run_id = str(data.get("run_id") or f"imp_{uuid.uuid4().hex[:10]}")
        raw_summary = data.get("summary")
        if not isinstance(raw_summary, dict):
            validation_errors.append("summary_invalid")
            summary = {"total": len(issues), "records_checked": 0}
        else:
            summary = dict(raw_summary)
        summary.setdefault("total", len(issues))

        self.last_run_id = run_id
        self.last_summary = summary
        self.last_cache_key = ""  # QA-FIX-01: imported JSON must never inherit prior analysis cache key
        self.last_result = None
        if schema_version == "1.0":
            try:
                self.last_result = QaRunResult.model_validate(data)
                if issue_ids_missing and len(self.last_result.issues) == len(raw_issues):
                    for raw, parsed_issue in zip(raw_issues, self.last_result.issues):
                        if isinstance(raw, dict) and not str(raw.get("issue_id") or "").strip():
                            parsed_issue.issue_id = ""
            except Exception:
                validation_errors.append("report_schema_invalid")
        if self.last_result is None:
            from types import SimpleNamespace

            raw_options = data.get("options")
            options = dict(raw_options) if isinstance(raw_options, dict) else {}
            if not isinstance(options.get("analyzers"), list):
                raw_analyzers = data.get("analyzers")
                options["analyzers"] = list(raw_analyzers) if isinstance(raw_analyzers, list) else []
            try:
                fallback_records_checked = int(summary.get("records_checked", 0) or 0)
            except (TypeError, ValueError):
                fallback_records_checked = 0
                validation_errors.append("summary_invalid")

            self.last_result = SimpleNamespace(  # type: ignore[assignment]
                schema_version=schema_version,
                run_id=run_id,
                profile_id=str(data.get("profile_id") or proj.profile_id),
                file_path=str(proj.xml_path),
                file_sha256=report_sha,
                records_checked=fallback_records_checked,
                issues=issues,
                summary=summary,
                options=options,
                analyzer_status=dict(data.get("analyzer_status") or {}) if isinstance(data.get("analyzer_status"), dict) else {},
                skipped_analyzers=list(data.get("skipped_analyzers") or []) if isinstance(data.get("skipped_analyzers"), list) else [],
                analyzer_errors=list(data.get("analyzer_errors") or []) if isinstance(data.get("analyzer_errors"), list) else [],
                coverage=dict(data.get("coverage") or {}) if isinstance(data.get("coverage"), dict) else {},
                analyzers_run=tuple(options.get("analyzers") or ()),
            )
        self._last_result_validation_errors = validation_errors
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
            "stale": False,
            "imported_issues": len(issues),
            "issue_ids_missing": issue_ids_missing,
            "validation_errors": list(validation_errors),
        }

    def _runs_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return _h_runs_list(self._run_snapshots)

    def _runs_compare(self, params: dict[str, Any]) -> dict[str, Any]:
        return _h_runs_compare(self._run_snapshots, params)

    def _release_result_quality(self, mandatory: set[str], current_sha: str) -> dict[str, Any]:
        result = self.last_result
        if result is None:
            return {
                "validation_errors": ["result_missing"],
                "validation_messages": ["Нет результата проверки."],
                "missing_mandatory_analyzers": sorted(mandatory),
                "optional_limitations": [],
            }

        errors = list(self._last_result_validation_errors)
        optional_limitations: list[str] = []

        def add_error(code: str) -> None:
            if code not in errors:
                errors.append(code)

        def enum_value(value: Any) -> str:
            return str(getattr(value, "value", value) or "")

        def count_value(value: Any, error_code: str) -> int:
            try:
                parsed = int(value or 0)
            except (TypeError, ValueError):
                add_error(error_code)
                return 0
            if parsed < 0:
                add_error(error_code)
                return 0
            return parsed

        result_schema = str(getattr(result, "schema_version", "") or "")
        if result_schema != "1.0":
            add_error("schema_version_missing" if not result_schema else "schema_version_unsupported")
        result_profile = str(getattr(result, "profile_id", "") or "")
        if self.project is not None and result_profile != self.project.profile_id:
            add_error("profile_mismatch")
        if str(getattr(result, "file_sha256", "") or "") != current_sha:
            add_error("result_sha_mismatch")

        coverage = getattr(result, "coverage", None)
        if not isinstance(coverage, dict):
            coverage = {}
            add_error("coverage_missing")
        execution = str(coverage.get("execution") or "")
        scope = str(coverage.get("scope") or "")
        if execution != "completed":
            add_error("execution_incomplete")
        if scope == "empty":
            add_error("scope_empty")
        elif scope not in {"full", "partial"}:
            add_error("coverage_scope_unknown")

        raw_files = coverage.get("files")
        files = [item for item in raw_files if isinstance(item, dict)] if isinstance(raw_files, list) else []
        if not files:
            add_error("coverage_files_missing")
        for item in files:
            file_sha = str(item.get("sha256") or "")
            if not file_sha or file_sha != current_sha:
                add_error("coverage_sha_mismatch")

        summary = getattr(result, "summary", {}) or {}
        if isinstance(summary, dict):
            records_checked = count_value(summary.get("records_checked", 0), "summary_invalid")
        else:
            records_checked = count_value(getattr(summary, "records_checked", 0), "summary_invalid")
        if not records_checked:
            records_checked = count_value(getattr(result, "records_checked", 0), "summary_invalid")
        records_seen = sum(count_value(item.get("records_seen", 0), "coverage_counts_invalid") for item in files)
        coverage_checked = sum(count_value(item.get("records_checked", 0), "coverage_counts_invalid") for item in files)
        zero_reasons = {str(item.get("zero_coverage_reason") or "") for item in files}
        project_record_count = len(self._baseline_translations)
        if project_record_count == 0:
            add_error("no_records_to_check")
        elif records_checked == 0 and zero_reasons.intersection({"no_translated_records", "no_eet_records"}):
            add_error("scope_empty")
            add_error("zero_records_checked")
        elif records_checked == 0:
            add_error("zero_records_checked")
        elif records_seen == 0 or records_checked > records_seen or coverage_checked != records_checked:
            add_error("coverage_record_count_mismatch")

        analyzer_status_raw = getattr(result, "analyzer_status", {}) or {}
        analyzer_status = dict(analyzer_status_raw) if isinstance(analyzer_status_raw, dict) else {}
        valid_statuses = {"ok", "partial", "unavailable", "error", "skipped", "fallback_no_hunspell"}
        for name, raw_status in analyzer_status.items():
            status_value = enum_value(raw_status)
            if status_value not in valid_statuses:
                add_error(f"analyzer_status_unknown:{name}")

        options = getattr(result, "options", {}) or {}
        selected_raw = options.get("analyzers") if isinstance(options, dict) else None
        selected = {str(item) for item in selected_raw} if isinstance(selected_raw, (list, tuple, set)) else set()
        unknown_selected = sorted(selected - set(ANALYZER_ORDER))
        for name in unknown_selected:
            add_error(f"analyzer_unknown:{name}")
        skipped_raw = getattr(result, "skipped_analyzers", []) or []
        skipped = {str(item) for item in skipped_raw} if isinstance(skipped_raw, (list, tuple, set)) else set()
        coverage_analyzers_raw = coverage.get("analyzers")
        coverage_analyzers = coverage_analyzers_raw if isinstance(coverage_analyzers_raw, dict) else {}
        missing_mandatory: list[str] = []
        for name in sorted(mandatory):
            top_status = enum_value(analyzer_status.get(name, ""))
            detail = coverage_analyzers.get(name)
            coverage_status = enum_value(detail.get("status", "")) if isinstance(detail, dict) else ""
            if name not in selected or name in skipped or top_status != "ok" or coverage_status != "ok":
                missing_mandatory.append(name)
                if name not in selected:
                    add_error(f"mandatory_analyzer_not_run:{name}")
                elif name in skipped or top_status == "skipped" or coverage_status == "skipped":
                    add_error(f"mandatory_analyzer_skipped:{name}")
                elif not top_status or not coverage_status:
                    add_error(f"mandatory_analyzer_status_missing:{name}")
                else:
                    add_error(f"mandatory_analyzer_failed:{name}:{top_status}:{coverage_status}")

        optional = selected - mandatory
        for name in sorted(optional):
            top_status = enum_value(analyzer_status.get(name, ""))
            detail = coverage_analyzers.get(name)
            coverage_status = enum_value(detail.get("status", "")) if isinstance(detail, dict) else ""
            if top_status != "ok" or coverage_status != "ok":
                optional_limitations.append(f"{name}:{top_status or 'missing'}/{coverage_status or 'missing'}")

        raw_limitations = coverage.get("limitations")
        if not isinstance(raw_limitations, list):
            add_error("coverage_limitations_invalid")
        limitations = [str(item) for item in raw_limitations] if isinstance(raw_limitations, list) else []
        optional_only_limitations = bool(limitations)
        for limitation in limitations:
            if limitation.startswith("analyzer_") and ":" in limitation:
                analyzer_name = limitation.rsplit(":", 1)[-1]
                if analyzer_name not in mandatory:
                    if limitation not in optional_limitations:
                        optional_limitations.append(limitation)
                    continue
            optional_only_limitations = False
            add_error(f"coverage_limitation:{limitation}")
        if coverage.get("complete_check") is not True and not (
            optional_only_limitations and execution == "completed" and scope == "partial"
        ):
            add_error("coverage_incomplete")

        result_status = enum_value(getattr(result, "status", ""))
        if result_status in {"error", "failed"}:
            add_error(f"result_status:{result_status}")

        messages: list[str] = []
        for error in errors:
            if error == "schema_version_missing":
                messages.append("Отчёт не содержит поддерживаемую версию схемы.")
            elif error == "schema_version_unsupported":
                messages.append("Версия схемы отчёта не поддерживается.")
            elif error == "report_schema_invalid":
                messages.append("Поля отчёта не соответствуют его схеме.")
            elif error == "profile_mismatch":
                messages.append("Профиль отчёта не совпадает с открытым проектом.")
            elif error in {"coverage_missing", "coverage_files_missing", "coverage_scope_unknown", "coverage_incomplete"}:
                messages.append("В отчёте нет подтверждения полного охвата проверки.")
            elif error == "no_records_to_check":
                messages.append("В XML нет записей для проверки.")
            elif error == "scope_empty":
                messages.append("Область проверки пуста, проверять нечего.")
            elif error == "zero_records_checked":
                messages.append("В XML есть записи, но проверка не охватила ни одной.")
            elif error == "coverage_record_count_mismatch":
                messages.append("Количество проверенных записей в отчёте не совпадает с данными по файлам.")
            elif error in {"coverage_sha_mismatch", "result_sha_mismatch"}:
                messages.append("Хеш файла в отчёте не совпадает с открытым XML.")
            elif error == "execution_incomplete":
                messages.append("В отчёте нет подтверждения успешного завершения проверки.")
            elif error.startswith("mandatory_analyzer_"):
                messages.append("Не подтверждено успешное выполнение обязательного анализатора.")
            elif error.startswith("analyzer_status_unknown:"):
                messages.append("В отчёте указан неизвестный статус анализатора.")
            elif error.startswith("coverage_limitation:"):
                messages.append("Охват проверки ограничен: " + error.split(":", 1)[1] + ".")
            else:
                messages.append(error)
        return {
            "validation_errors": errors,
            "validation_messages": list(dict.fromkeys(messages)),
            "missing_mandatory_analyzers": missing_mandatory,
            "optional_limitations": optional_limitations,
            "project_record_count": project_record_count,
            "records_checked": records_checked,
        }

    def _release_preflight(self, params: dict[str, Any]) -> dict[str, Any]:
        """Evaluate release readiness for the currently open XML (AUD-21)."""
        self._require_project()
        mandatory = {str(a) for a in (params.get("mandatory_analyzers") or ("technical", "game_rules"))}
        drafts: list[Any] = []
        drafts_available = True
        try:
            draft_result = self._draft_list({})
            if not isinstance(draft_result, dict) or not isinstance(draft_result.get("drafts"), list):
                raise ServiceError("internal", "draft.list returned an invalid response")
            drafts = draft_result["drafts"]
        except Exception:
            drafts_available = False

        if self.last_result is None:
            if not drafts_available:
                status = "unverified"
                message = "Не удалось прочитать состояние черновиков, готовность нельзя подтвердить."
                errors = ["drafts_unavailable"]
            elif drafts:
                status = "pending_drafts"
                message = f"Есть несохранённые черновики: {len(drafts)}."
                errors = []
            else:
                status = "not_checked"
                message = "Проверка ещё не выполнялась."
                errors = []
            return {
                "status": status,
                "ready": False,
                "pending_drafts": len(drafts),
                "stale": True,
                "blocking_errors": 0,
                "warnings": 0,
                "info": 0,
                "missing_mandatory_analyzers": sorted(mandatory),
                "validation_errors": errors,
                "validation_messages": [message],
                "optional_limitations": [],
                "drafts_available": drafts_available,
                "records_total": len(self._baseline_translations),
                "records_checked": 0,
                "message": message,
            }

        stale, current_sha = self._check_result_staleness()
        self._result_stale = stale
        quality = self._release_result_quality(mandatory, current_sha)
        errors = list(quality["validation_errors"])
        messages = list(quality["validation_messages"])
        missing_mandatory = list(quality["missing_mandatory_analyzers"])
        optional_limitations = list(quality["optional_limitations"])
        if not drafts_available and "drafts_unavailable" not in errors:
            errors.append("drafts_unavailable")
            messages.append("Не удалось прочитать состояние черновиков, готовность нельзя подтвердить.")

        blocking = 0
        warnings = 0
        info = 0
        for issue in self.last_result.issues:
            sv = issue.severity.value if hasattr(issue.severity, "value") else str(issue.severity)
            if sv in ("critical", "error"):
                blocking += 1
            elif sv == "warning":
                warnings += 1
            else:
                info += 1

        if not drafts_available:
            status = "unverified"
            msg = "Не удалось прочитать состояние черновиков, готовность нельзя подтвердить."
        elif drafts:
            status = "pending_drafts"
            msg = f"Есть несохранённые черновики: {len(drafts)}."
        elif stale:
            status = "stale"
            msg = "XML изменился после последней проверки. Перепроверьте файл."
        elif quality["project_record_count"] == 0:
            status = "no_records"
            msg = "В XML нет записей для проверки."
        elif missing_mandatory:
            status = "partial"
            msg = f"Проверка неполная: не подтверждён запуск обязательных модулей ({', '.join(missing_mandatory)})."
        elif errors:
            status = "unverified"
            msg = "Готовность не подтверждена. " + " ".join(messages[:3])
        elif blocking > 0:
            status = "blocked"
            msg = f"Найдены блокирующие ошибки: {blocking}."
        elif optional_limitations:
            status = "ready_with_warnings"
            msg = "Обязательная проверка выполнена. Ограничения необязательных модулей: " + ", ".join(optional_limitations)
        else:
            status = "ready"
            msg = "Блокирующих ошибок нет, снимок актуален."

        return {
            "status": status,
            "ready": status in {"ready", "ready_with_warnings"},
            "pending_drafts": len(drafts),
            "stale": stale,
            "blocking_errors": blocking,
            "warnings": warnings,
            "info": info,
            "missing_mandatory_analyzers": missing_mandatory,
            "validation_errors": errors,
            "validation_messages": list(dict.fromkeys(messages)),
            "optional_limitations": optional_limitations,
            "drafts_available": drafts_available,
            "records_total": quality["project_record_count"],
            "records_checked": quality["records_checked"],
            "revision": self._xml_revision,
            "file_sha256": current_sha,
            "message": msg,
        }
