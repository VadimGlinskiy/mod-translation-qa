from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders, split_sentence_spans

_EN_NEGATION = re.compile(
    r"\b(?:not|no|never|none|nobody|nothing|neither|nor|cannot)\b|n't\b",
    re.IGNORECASE,
)
_RU_NEGATION = re.compile(r"\b(?:не|ни|нет|никогда|ничего|никто|нигде)\b", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class SemanticAnalyzer(BaseAnalyzer):
    name = "semantic"
    thread_safe = True

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if _kind(record, context) in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        original, translation = record.original, record.translation
        if not original.strip() or not translation.strip():
            return
        placeholder_patterns = context.profile.rules.placeholder_patterns
        orig_plain = mask_tags_and_placeholders(original, placeholder_patterns)
        trans_plain = mask_tags_and_placeholders(translation, placeholder_patterns)

        missing_digits = Counter(_DIGITS.findall(orig_plain)) - Counter(_DIGITS.findall(trans_plain))
        if missing_digits:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="number_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message=f"В переводе нет чисел из оригинала: {dict(missing_digits)}",
                original_fragment=" ".join(missing_digits.elements()),
                confidence=0.6,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        orig_neg = bool(_EN_NEGATION.search(orig_plain))
        trans_neg = bool(_RU_NEGATION.search(trans_plain))
        if orig_neg and not trans_neg:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="negation_lost",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="В оригинале есть отрицание, в переводе оно не найдено",
                original_fragment=original[:160],
                confidence=0.55,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )
        elif trans_neg and not orig_neg:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="negation_added",
                severity=Severity.INFO,
                category=IssueCategory.SEMANTIC,
                message="В переводе есть отрицание, которого нет в оригинале",
                original_fragment=translation[:160],
                confidence=0.45,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        orig_sentences = len(split_sentence_spans(orig_plain))
        trans_sentences = len(split_sentence_spans(trans_plain))
        if orig_sentences >= 2 and trans_sentences < orig_sentences:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="possible_omission",
                severity=Severity.WARNING if trans_sentences == 0 else Severity.INFO,
                category=IssueCategory.SEMANTIC,
                message=f"В оригинале {orig_sentences} предложений, в переводе {trans_sentences}",
                original_fragment=original[:160],
                confidence=0.5,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        if len(original) > 40:
            ratio = len(translation) / max(1, len(original))
            if ratio < 0.25:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="suspiciously_short",
                    severity=Severity.WARNING,
                    category=IssueCategory.SEMANTIC,
                    message=f"Перевод подозрительно короче оригинала (ratio={ratio:.2f})",
                    original_fragment=original[:160],
                    confidence=0.5,
                    source="heuristic",
                    evidence=["ORIGINAL", "TRADUIT"],
                )
            elif ratio > 3.0:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="suspiciously_long",
                    severity=Severity.INFO,
                    category=IssueCategory.SEMANTIC,
                    message=f"Перевод подозрительно длиннее оригинала (ratio={ratio:.2f})",
                    original_fragment=original[:160],
                    confidence=0.4,
                    source="heuristic",
                    evidence=["ORIGINAL", "TRADUIT"],
                )

        if "?" in orig_plain and "?" not in trans_plain:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="question_lost",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="В оригинале вопрос, в переводе нет вопросительного знака",
                original_fragment=original[:160],
                confidence=0.5,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )
