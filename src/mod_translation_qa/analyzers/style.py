from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.analyzers.style_appropriateness import check_style_appropriateness
from mod_translation_qa.core.models import (
    Actionability,
    AutofixLevel,
    ConfidenceLevel,
    EetRecord,
    Issue,
    IssueCategory,
    RecordKind,
    ReviewStatus,
    Severity,
)
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders, split_sentence_spans

_REPEAT_WORD_RE = re.compile(r"\b([А-Яа-яЁёA-Za-z]{3,})\s+\1\b", re.IGNORECASE)
_DOUBLE_SPACE_RE = re.compile(r" {2,}")
_SLANG_BOOK_RE = re.compile(
    r"\b(?:окей|прикольно|чувак|норм|фигня|красавчик)\b",
    re.IGNORECASE,
)


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class StyleAnalyzer(BaseAnalyzer):
    name = "style"
    thread_safe = True

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = _kind(record, context)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip():
            return
        for match in _REPEAT_WORD_RE.finditer(text):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="repeated_word",
                severity=Severity.WARNING,
                category=IssueCategory.STYLE,
                message=f"Повтор слова «{match.group(1)}»",
                original_fragment=match.group(0),
                suggestion=match.group(1),
                fragment_start=match.start(),
                fragment_end=match.end(),
                confidence=0.9,
            )
        for match in _DOUBLE_SPACE_RE.finditer(text):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="double_space",
                severity=Severity.INFO,
                category=IssueCategory.STYLE,
                message="Двойной пробел",
                original_fragment=match.group(0),
                suggestion=" ",
                fragment_start=match.start(),
                fragment_end=match.end(),
                confidence=0.8,
            )
        masked = mask_tags_and_placeholders(text, context.profile.rules.placeholder_patterns)
        max_words = context.profile.rules.max_sentence_words
        for start, end in split_sentence_spans(masked):
            sentence = masked[start:end]
            words = len(re.findall(r"[А-Яа-яЁёA-Za-z]+", sentence))
            if words > max_words:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="long_sentence",
                    severity=Severity.INFO,
                    category=IssueCategory.STYLE,
                    message=f"Длинное предложение: {words} слов (порог {max_words})",
                    original_fragment=text[start:end][:160],
                    fragment_start=start,
                    fragment_end=end,
                    confidence=0.6,
                )
        for hit in check_style_appropriateness(
            profile_id=context.profile.meta.id,
            kind=kind,
            original=record.original,
            translation=text,
            morph=context.morph,
            placeholder_patterns=context.profile.rules.placeholder_patterns,
        ):
            iss = make_issue(
                record,
                analyzer=self.name,
                rule_id=hit.rule_id,
                severity=Severity.INFO,
                category=IssueCategory.STYLE,
                message=hit.message,
                original_fragment=hit.fragment,
                fragment_start=hit.start,
                fragment_end=hit.end,
                confidence=0.45,
                autofix_level=AutofixLevel.NONE,
                source=hit.source,
            )
            iss.confidence_level = ConfidenceLevel.LOW
            iss.review_status = ReviewStatus.NEEDS_REVIEW
            iss.actionability = Actionability.REVIEW_ONLY
            iss.blocking = False
            yield iss
        if kind == RecordKind.BOOK_TEXT:
            reg_match = _SLANG_BOOK_RE.search(text)
            if reg_match:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="contextual_register_hint",
                    severity=Severity.INFO,
                    category=IssueCategory.STYLE,
                    message=f"Разговорный сленг в книжном тексте: «{reg_match.group(0)}»",
                    original_fragment=reg_match.group(0),
                    fragment_start=reg_match.start(),
                    fragment_end=reg_match.end(),
                    confidence=0.45,
                )
        lowered = text.casefold()
        for cliche in context.dictionaries.style_cliches:
            index = lowered.find(cliche.casefold())
            if index >= 0:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="style_cliche",
                    severity=Severity.INFO,
                    category=IssueCategory.STYLE,
                    message=f"Канцеляризм или калька: «{cliche}»",
                    original_fragment=text[index : index + len(cliche)],
                    fragment_start=index,
                    fragment_end=index + len(cliche),
                    confidence=0.5,
                )
