from __future__ import annotations

from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import AutofixLevel, EetRecord, Issue, IssueCategory, RecordKind
from mod_translation_qa.morphology.agreement import check_morphology


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class MorphologyAnalyzer(BaseAnalyzer):
    name = "morphology"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if _kind(record, context) in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        if not record.translation.strip():
            return
        findings = check_morphology(
            record.translation,
            context.morph,
            min_confidence=float(self.option("min_confidence", context.config.min_confidence)),
            check_agreement_enabled=bool(self.option("check_agreement", True)),
            check_prepositions_enabled=bool(self.option("check_prepositions", True)),
            check_numerals_enabled=bool(self.option("check_numerals", True)),
            placeholder_patterns=context.profile.rules.placeholder_patterns,
            is_allowed_word=context.dictionaries.is_allowed_word,
        )
        for finding in findings:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id=finding.rule_id,
                severity=finding.severity,
                category=IssueCategory.MORPHOLOGY,
                message=finding.message,
                original_fragment=finding.fragment,
                suggestion=finding.suggestion,
                fragment_start=finding.start,
                fragment_end=finding.end,
                confidence=finding.confidence,
                autofix_level=AutofixLevel.REVIEW if finding.suggestion else AutofixLevel.NONE,
                source="pymorphy3+profile",
            )
