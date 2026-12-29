from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.context.records import RecordNeighbors, quest_of, speaker_of
from mod_translation_qa.core.models import QaRunResult, RecordFilter
from mod_translation_qa.core.pipeline import Pipeline
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.profiles.base import Profile
from mod_translation_qa.profiles.loader import load_profile


_BACKUP_XML_NAMES = {"orig_backup.xml", "backup.xml"}


def _is_backup_xml(path: Path) -> bool:
    name = path.name.casefold()
    return name in _BACKUP_XML_NAMES or name.endswith(".bak.xml") or ".backup." in name


def _select_xml_targets(translation: str | Path | list[str | Path]) -> tuple[list[Path], list[dict[str, str]]]:
    excluded: list[dict[str, str]] = []
    if isinstance(translation, (list, tuple)):
        files = [Path(p) for p in translation]
    else:
        target = Path(translation)
        if target.is_dir():
            files = []
            for p in sorted(target.glob("*.xml")):
                if _is_backup_xml(p):
                    excluded.append({"path": str(p.resolve()), "reason": "backup_file"})
                else:
                    files.append(p)
        else:
            files = [target]
    if not files:
        raise ValueError(f"No XML files found in {translation}")
    return [p.resolve() for p in files], excluded


def _xml_files(translation: str | Path | list[str | Path]) -> list[Path]:
    files, _ = _select_xml_targets(translation)
    return files


class QAEngine:
    """Stable entry point for Python callers and AI agents."""

    def __init__(
        self,
        profile: str | Path | Profile = "morrowind",
        config: QaConfig | None = None,
    ) -> None:
        self.profile = profile if isinstance(profile, Profile) else load_profile(profile)
        self.config = config or QaConfig.from_env()

    def check_project(
        self,
        translation: str | Path | list[str | Path],
        context: str | Path | list[str | Path] | None = None,
        *,
        analyzers: set[str] | None = None,
        only_translated: bool = True,
        statuses: set[str] | None = None,
        limit: int | None = None,
        progress: bool = True,
        progress_callback=None,
    ) -> QaRunResult:
        """Post-translation QA with automatic context discovery across all mod XML files."""
        if isinstance(translation, (str, Path)):
            work_dir = Path(translation)
            if (work_dir / "out").is_dir() and (work_dir / "orig_backup.xml").is_file():
                return self._check_translator_work(
                    work_dir,
                    analyzers=analyzers,
                    only_translated=only_translated,
                    statuses=statuses,
                    limit=limit,
                    progress=progress,
                )
        files, excluded_files = _select_xml_targets(translation)
        if context is None:
            context_dirs = None
        else:
            context_dirs = context if isinstance(context, (list, tuple)) else [context]

        discovery = ContextDiscovery()
        if len(files) == 1:
            project_context = discovery.discover(files[0], context_dirs)
            resolver = None
        else:
            project_context = None
            resolver = lambda p: discovery.discover(p, context_dirs)

        result = Pipeline(
            self.profile,
            self.config,
            analyzers=analyzers,
            record_filter=RecordFilter(
                only_translated=only_translated,
                statuses=statuses,
                limit=limit,
            ),
            progress=progress,
            progress_callback=progress_callback,
            project_context=project_context,
            context_resolver=resolver,
        ).run_many(files)
        result.coverage["target_selection"] = {
            "profile": self.profile.meta.id,
            "selected_files": [str(p) for p in files],
            "excluded_files": excluded_files,
        }
        return result

    def _check_translator_work(
        self,
        work_dir: Path,
        *,
        analyzers: set[str] | None,
        only_translated: bool,
        statuses: set[str] | None,
        limit: int | None,
        progress: bool,
    ) -> QaRunResult:
        from mod_translation_qa.integrations.eet import (
            translator_integration_for_profile,
        )
        from mod_translation_qa.parsers.eet_parser import EetParser

        work = work_dir.resolve()
        adapter = translator_integration_for_profile(self.profile.meta.id)
        with TemporaryDirectory(prefix="modqa-eet-") as temp_dir:
            effective_xml, source_kind, context_xml = adapter.materialize_work_xml(
                work, Path(temp_dir) / "effective.xml"
            )
            project_context = ContextDiscovery().discover(context_xml, work)
            result = Pipeline(
                self.profile,
                self.config,
                analyzers=analyzers,
                record_filter=RecordFilter(
                    only_translated=only_translated,
                    statuses=statuses,
                    limit=limit,
                ),
                progress=progress,
                project_context=project_context,
            ).run(effective_xml)
            audit_import = adapter.import_audit_report(work, effective_xml, result)
            if audit_import.warning:
                result.context_warnings.append(audit_import.warning)
            result.options["translator_audit_imported"] = audit_import.imported_count
            result.options["translator_audit_duplicates_skipped"] = audit_import.duplicate_count
            result.file_path = str(work)
            result.files = [str(work)]
            result.document.path = str(context_xml)
            result.options["translator_work_dir"] = str(work)
            result.options["translator_source"] = source_kind
            result.options["translator_integration"] = adapter.name
            return result

    def check_file(
        self,
        path: str | Path,
        *,
        analyzers: set[str] | None = None,
        only_translated: bool = True,
        statuses: set[str] | None = None,
        record_ids: set[str] | None = None,
        limit: int | None = None,
        progress: bool = True,
        progress_callback=None,
        issue_callback=None,
        cancel_event=None,
        pause_event=None,
        context: str | Path | ProjectContext | None = None,
    ) -> QaRunResult:
        if isinstance(context, ProjectContext):
            project_context = context
        elif context is not None:
            project_context = ContextDiscovery().discover(path, context)
        else:
            project_context = ContextDiscovery().discover(path)
        record_filter = RecordFilter(
            only_translated=only_translated,
            statuses=statuses,
            record_ids=record_ids,
            limit=limit,
        )
        pipeline = Pipeline(
            self.profile,
            self.config,
            analyzers=analyzers,
            record_filter=record_filter,
            progress=progress,
            progress_callback=progress_callback,
            issue_callback=issue_callback,
            cancel_event=cancel_event,
            pause_event=pause_event,
            project_context=project_context,
        )
        return pipeline.run(path)

    def apply_fixes(
        self,
        path: str | Path,
        *,
        mode: str = "safe",
        dry_run: bool = False,
        interactive: bool = False,
        yes: bool = False,
        progress: bool = True,
        issue_ids: set[str] | None = None,
        analyzers: set[str] | None = None,
        export_patch_path: str | Path | None = None,
    ):
        from mod_translation_qa.autofix.engine import AutoFixEngine

        return AutoFixEngine(self).run(
            path,
            mode=mode,
            dry_run=dry_run,
            interactive=interactive,
            yes=yes,
            progress=progress,
            issue_ids=issue_ids,
            analyzers=analyzers,
            export_patch_path=export_patch_path,
        )

    def get_record_context(
        self,
        xml_path: str | Path,
        record_id: str,
        *,
        record_ordinal: int | None = None,
    ) -> dict:
        """Return a single record with original, translation, neighbors and glossary matches."""
        parser = EetParser(
            max_file_bytes=self.config.max_file_bytes,
            max_field_chars=self.config.max_field_chars,
        )
        document = parser.open(xml_path)
        neighbors = RecordNeighbors()
        neighbors.index(document.iter_records())
        from mod_translation_qa.dictionaries.manager import DictionaryManager

        dictionaries = DictionaryManager(self.profile)
        found = next(
            (
                record
                for record in document.iter_records()
                if record.record_id == record_id
                and (record_ordinal is None or record.ordinal == record_ordinal)
            ),
            None,
        )
        if found is None:
            raise KeyError(f"Record not found: {record_id}")
        matches = [
            {"source": m.text, "approved": m.entry.all_targets(), "origin": m.entry.origin}
            for m in dictionaries.terminology_matches(
                found.original, found.identity.grup, found.identity.champ
            )
        ]
        neighbor_context = neighbors.enrich_issue_context(found, {})
        return {
            "name": "QA-AGENT-RECORD",
            "locator": found.identity.locator(),
            "ordinal": found.ordinal,
            "file_path": str(Path(xml_path).resolve()),
            "original": found.original,
            "translation": found.translation,
            "status": found.status,
            "comment": found.comment,
            "speaker": speaker_of(found),
            "quest": quest_of(found),
            "previous": neighbor_context.get("previous"),
            "next": neighbors.next_of(found),
            "same_group": neighbor_context.get("same_group", False),
            "context_order_reliable": neighbor_context.get("context_order_reliable", False),
            "glossary_matches": matches,
        }

    def recheck_record(
        self,
        xml_path: str | Path,
        record_id: str,
        *,
        analyzers: set[str] | None = None,
        progress: bool = False,
    ) -> QaRunResult:
        return self.check_file(
            xml_path,
            analyzers=analyzers,
            record_ids={record_id},
            only_translated=False,
            progress=progress,
        )
