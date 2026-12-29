from __future__ import annotations

from collections import Counter
from pathlib import Path

from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.autofix.journal import append_result
from mod_translation_qa.autofix.patch_export import export_patch
from mod_translation_qa.autofix.rules import (
    ProposalRejected,
    build_proposal,
    eligible,
    mode_max_level,
    resolve_conflicts,
)
from mod_translation_qa.autofix.validator import validate
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.exceptions import ConfigurationError
from mod_translation_qa.core.models import (
    EetRecord,
    FixProposal,
    FixResult,
    Issue,
    Severity,
)
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit

_POST_CHECK_ANALYZERS = {"technical", "morphology", "terminology"}


def _blocking_signatures(issues, record_ids: set[str]) -> Counter[tuple[str, str, str, str, str]]:
    return Counter(
        (
            issue.record_uid or issue.record_id,
            issue.analyzer,
            issue.rule_id,
            issue.severity.value,
            issue.original_fragment,
        )
        for issue in issues
        if issue.record_id in record_ids
        and issue.analyzer in _POST_CHECK_ANALYZERS
        and issue.severity in {Severity.ERROR, Severity.CRITICAL}
    )


class AutoFixEngine:
    def __init__(self, qa_engine: QAEngine) -> None:
        self.qa = qa_engine

    def run(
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
    ) -> FixResult:
        mode_max_level(mode)
        if mode != "safe" and not dry_run and not interactive and not yes:
            raise ConfigurationError(
                "review/ai fixes need interactive or explicit confirmation (yes); use dry_run for preview"
            )
        target = Path(path)
        qa_result = self.qa.check_file(target, analyzers=analyzers, progress=progress)
        conflicting_records = {
            issue.record_ordinal
            for issue in qa_result.issues
            if issue.rule_id == "context_source_conflict" and issue.record_ordinal >= 0
        }
        all_candidates = [
            issue
            for issue in qa_result.issues
            if (not issue_ids or issue.issue_id in issue_ids)
            and issue.autofix_level.value != "none"
            and issue.suggestion
            and issue.fragment_start is not None
        ]
        blocked_by_glossary = [issue for issue in all_candidates if issue.record_ordinal in conflicting_records]
        candidates = [issue for issue in all_candidates if issue.record_ordinal not in conflicting_records]
        if not candidates:
            return FixResult(
                run_id=qa_result.run_id,
                file_path=str(target.resolve()),
                status="no_changes",
                skipped=len(blocked_by_glossary),
                messages=[
                    f"{issue.record_id}/{issue.rule_id}: skipped because the source term has a glossary conflict"
                    for issue in blocked_by_glossary[:50]
                ],
            )

        needed = {issue.record_ordinal for issue in candidates if issue.record_ordinal >= 0}
        records = self._load_records(target, needed)
        proposals: list[FixProposal] = []
        skipped = len(blocked_by_glossary)
        messages: list[str] = [
            f"{issue.record_id}/{issue.rule_id}: skipped because the source term has a glossary conflict"
            for issue in blocked_by_glossary[:50]
        ]
        for issue in candidates:
            if not eligible(issue, mode):
                skipped += 1
                continue
            record = records.get(issue.record_ordinal)
            if record is None:
                skipped += 1
                messages.append(f"{issue.record_id}: record not found")
                continue
            try:
                proposal = build_proposal(issue, record)
            except ProposalRejected as exc:
                skipped += 1
                messages.append(f"{issue.record_id}/{issue.rule_id}: {exc}")
                continue
            ok, reason = validate(proposal, record, self.qa.profile)
            if not ok:
                skipped += 1
                messages.append(f"{issue.record_id}/{issue.rule_id}: {reason}")
                continue
            proposals.append(proposal)

        kept, conflicts = resolve_conflicts(proposals)
        if interactive and not yes:
            kept = self._ask(kept)
        result = FixResult(
            run_id=qa_result.run_id,
            file_path=str(target.resolve()),
            skipped=skipped,
            conflicts=conflicts,
            proposals=kept,
            messages=messages[:50],
        )
        if not kept:
            result.status = "no_changes"
            return result
        if dry_run:
            result.status = "preview"
            return result
        if export_patch_path is not None:
            patch_path, updated = export_patch(kept, export_patch_path)
            result.applied = updated
            result.status = "patch_exported"
            result.messages.append(f"translator patch exported: {patch_path}")
            return result

        backup_dir = self.qa.config.backup_dir or target.parent / ".qa_backups"
        journal_dir = self.qa.config.journal_dir or target.parent / ".qa_journal"
        edits = [
            TextEdit(
                record_ordinal=p.record_ordinal,
                record_id=p.record_id,
                fragment_start=p.fragment_start,
                fragment_end=p.fragment_end,
                before_fragment=p.before_fragment,
                after_fragment=p.after_fragment,
                before_text=p.before_text,
                after_text=p.after_text,
                rule_id=p.rule_id,
                level=p.level.value,
            )
            for p in kept
        ]
        writer = EetWriter(
            EetParser(
                max_file_bytes=self.qa.config.max_file_bytes,
                max_field_chars=self.qa.config.max_field_chars,
            )
        )
        written = writer.apply(
            target,
            edits,
            expected_file_sha256=qa_result.file_sha256,
            backup_dir=backup_dir,
            journal_dir=journal_dir,
            run_id=qa_result.run_id,
            metadata={"profile": self.qa.profile.meta.id, "mode": mode},
        )
        result.applied = written.updated
        result.backup_path = str(written.backup_path) if written.backup_path else None
        result.journal_path = str(written.journal_path) if written.journal_path else None
        result.status = "applied"
        if written.journal_error:
            result.messages.append(written.journal_error)

        changed_ids = {p.record_id for p in kept}
        if changed_ids:
            post = self.qa.check_file(
                target,
                analyzers=_POST_CHECK_ANALYZERS,
                record_ids=changed_ids,
                progress=False,
            )
            result.post_check_status = post.status.value
            before_errors = _blocking_signatures(qa_result.issues, changed_ids)
            after_errors = _blocking_signatures(post.issues, changed_ids)
            if after_errors - before_errors:
                rollback_run(qa_result.run_id, journal_dir)
                result.status = "rolled_back"
                result.messages.append("post-check found new blocking errors; changes rolled back")
            else:
                try:
                    append_result(
                        result.journal_path,
                        "post_check_passed",
                        post_check_status=result.post_check_status,
                    )
                except Exception as exc:
                    result.messages.append(
                        f"could not record post-check result: {type(exc).__name__}: {exc}"
                    )
        return result

    def _load_records(self, path: Path, needed: set[int]) -> dict[int, EetRecord]:
        if not needed:
            return {}
        parser = EetParser(
            max_file_bytes=self.qa.config.max_file_bytes,
            max_field_chars=self.qa.config.max_field_chars,
        )
        document = parser.open(path)
        records: dict[int, EetRecord] = {}
        for record in document.iter_records():
            if record.ordinal in needed:
                records[record.ordinal] = record
                if len(records) == len(needed):
                    break
        return records

    def _ask(self, proposals: list[FixProposal]) -> list[FixProposal]:
        selected: list[FixProposal] = []
        apply_all = False
        for proposal in proposals:
            if apply_all:
                selected.append(proposal)
                continue
            print(
                f"\n{proposal.record_id} [{proposal.analyzer}/{proposal.rule_id}] "
                f"({proposal.level.value}, conf={proposal.confidence:.2f})\n"
                f"  before: {proposal.before_fragment!r}\n"
                f"  after : {proposal.after_fragment!r}"
            )
            answer = input("Apply? [y/N/a/q] ").strip().lower()
            if answer == "q":
                break
            if answer == "a":
                apply_all = True
                selected.append(proposal)
            elif answer in {"y", "yes", "д", "да"}:
                selected.append(proposal)
        return selected
