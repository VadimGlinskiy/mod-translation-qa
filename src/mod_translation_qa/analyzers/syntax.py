from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders

_PAIRS = {"«": "»", "(": ")", "[": "]", "{": "}"}
_REPEATED_PUNCT_RE = re.compile(r"([,;:])\1+")


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class SyntaxAnalyzer(BaseAnalyzer):
    name = "syntax"
    thread_safe = True

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if _kind(record, context) in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip():
            return
        masked = mask_tags_and_placeholders(text, context.profile.rules.placeholder_patterns)
        for opening, closing in _PAIRS.items():
            if masked.count(opening) != masked.count(closing):
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="unbalanced_pair",
                    severity=Severity.WARNING,
                    category=IssueCategory.SYNTAX,
                    message=f"Несбалансированные парные знаки: {opening}{closing}",
                    original_fragment=f"{opening}{closing}",
                    confidence=0.7,
                )
        if masked.count('"') % 2:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="unbalanced_quotes",
                severity=Severity.INFO,
                category=IssueCategory.SYNTAX,
                message="Нечётное число прямых кавычек",
                original_fragment='"',
                confidence=0.5,
            )
        for match in _REPEATED_PUNCT_RE.finditer(masked):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="repeated_punctuation",
                severity=Severity.INFO,
                category=IssueCategory.SYNTAX,
                message=f"Повтор пунктуации: {match.group(0)}",
                original_fragment=match.group(0),
                suggestion=match.group(1),
                fragment_start=match.start(),
                fragment_end=match.end(),
                confidence=0.6,
            )
