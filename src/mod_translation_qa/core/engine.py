from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.context.records import RecordNeighbors, quest_of, speaker_of
from mod_translation_qa.core.models import Issue, IssueCategory, QaRunResult, RecordFilter, Severity
from mod_translation_qa.core.pipeline import Pipeline
from mod_translation_qa.core.scoring import qa_status, score_issues, summarize
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.profiles.base import Profile
from mod_translation_qa.profiles.loader import load_profile


def _xml_files(translation: str | Path | list[str | Path]) -> list[Path]:
    if isinstance(translation, (list, tuple)):
        files = [Path(p) for p in translation]
    else:
        target = Path(translation)
        if target.is_dir():
            files = sorted(target.glob("*.xml"))
        else:
            files = [target]
    if not files:
        raise ValueError(f"No XML files found in {translation}")
    return [p.resolve() for p in files]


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
        files = _xml_files(translation)
        if context is None:
            context_dirs = None
        else:
            context_dirs = context if isinstance(context, (list, tuple)) else [context]
        project_context = ContextDiscovery().discover(files[0], context_dirs)
        return Pipeline(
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
        ).run_many(files)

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
            load_audit_report,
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
            if adapter.name == "oblivion-mod-translator":
                audit_report, audit_warning = load_audit_report(work)
            else:
                audit_report, audit_warning = None, None
            imported_count = 0
            duplicate_count = 0
            if audit_report is not None:
                records = {record.ordinal: record for record in EetParser().open(effective_xml).iter_records()}
                existing_rules = {(issue.record_ordinal, issue.rule_id) for issue in result.issues}
                equivalent_rules = {
                    "missing_translation": {"empty_translation"},
                    "forbidden_glyph": {"forbidden_glyph"},
                    "cp1251_encoding": {"charset_error"},
                    "space_before_punctuation": {"space_before_punctuation"},
                    "book_html_tags": {"tag_mismatch", "book_dropcap_mismatch"},
                }
                for item in audit_report["issues"]:
                    if not isinstance(item, dict):
                        audit_warning = "Skipped malformed entries in audit_report.json"
                        continue
                    try:
                        ordinal = int(item["record_index"])
                        rule_id = str(item["rule_id"])
                        severity = Severity(item["severity"])
                        if severity not in {Severity.ERROR, Severity.WARNING}:
                            raise ValueError("unsupported severity")
                    except (KeyError, TypeError, ValueError):
                        audit_warning = "Skipped malformed entries in audit_report.json"
                        continue
                    aliases = equivalent_rules.get(rule_id, set())
                    if any((ordinal, alias) in existing_rules for alias in aliases):
                        duplicate_count += 1
                        continue
                    record = records.get(ordinal)
                    issue = Issue(
                        record_id=str(item.get("record_id") or (record.record_id if record else f"AUDIT:{ordinal}")),
                        record_uid=record.record_uid if record else "",
                        record_ordinal=ordinal,
                        analyzer="translator_audit",
                        rule_id=rule_id,
                        severity=severity,
                        category=(
                            IssueCategory.STYLE
                            if rule_id == "dialogue_vy"
                            else IssueCategory.GRAMMAR
                            if rule_id == "player_gender_suspect"
                            else IssueCategory.TECHNICAL
                        ),
                        message=str(item.get("message", "")),
                        original_text=str(item.get("original", "")),
                        translated_text=str(item.get("translation", "")),
                        source="audit_report.json",
                        evidence=["audit_report.json"],
                        file_path=str(work),
                        context={"translator_rule_id": rule_id, "details": item.get("details", {})},
                    )
                    result.issues.append(issue)
                    imported_count += 1
                result.summary = summarize(result.issues, records_checked=result.summary.records_checked)
                result.score = round(score_issues(result.issues), 2)
                result.status = qa_status(result.issues, analyzer_errors=result.analyzer_errors)
            if audit_warning:
                result.context_warnings.append(audit_warning)
            result.options["translator_audit_imported"] = imported_count
            result.options["translator_audit_duplicates_skipped"] = duplicate_count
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
