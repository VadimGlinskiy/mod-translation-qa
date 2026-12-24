from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import WORD_TOKEN_RE, norm_text


def _translation_key(value: str, morph) -> str:
    normalized = norm_text(value).casefold()

    def lemma(match) -> str:
        token = match.group(0)
        info = morph.best(token)
        return info.normal_form.casefold() if info and info.is_known else token.casefold()

    return WORD_TOKEN_RE.sub(lemma, normalized)


def _replace_approved_variants(text: str, record: EetRecord, context: AnalyzerContext) -> str:
    for match in context.dictionaries.terminology_matches(
        record.original, record.identity.grup, record.identity.champ
    ):
        canonical = _translation_key(match.entry.target, context.morph)
        for variant in match.entry.all_targets():
            variant_key = _translation_key(variant, context.morph)
            if not variant_key or variant_key == canonical:
                continue
            pattern = re.compile(
                rf"(?<![A-Za-zА-Яа-яЁё0-9]){re.escape(variant_key)}(?![A-Za-zА-Яа-яЁё0-9])"
            )
            text = pattern.sub(canonical, text)
    return text


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class ConsistencyAnalyzer(BaseAnalyzer):
    name = "consistency"

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._seen: dict[tuple[str, str, str], tuple[str, str, int, str, str, str]] = {}
        self._conflicts: dict[tuple[str, str, str], dict[str, tuple[str, str, int, str, str]]] = {}

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if _kind(record, context) in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return ()
        original = norm_text(record.original)
        translation = norm_text(record.translation)
        if not original or not translation:
            return ()
        if len(original) < int(self.option("min_original_length", 25)):
            return ()
        key = (record.identity.grup, record.identity.champ, original.casefold())
        normalized = _replace_approved_variants(
            _translation_key(translation, context.morph), record, context
        )
        current = (
            record.record_id,
            record.record_uid,
            record.ordinal,
            normalized,
            translation,
            context.current_file_path,
        )
        previous = self._seen.get(key)
        if previous is None:
            self._seen[key] = current
            return ()
        if previous[3] != normalized:
            variants = self._conflicts.setdefault(key, {})
            variants.setdefault(previous[3], (previous[0], previous[1], previous[2], previous[4], previous[5]))
            variants.setdefault(normalized, (current[0], current[1], current[2], current[4], current[5]))
        return ()

    def finalize(self, context: AnalyzerContext) -> Iterable[Issue]:
        for (grup, champ, original), variants in self._conflicts.items():
            if len(variants) < 2:
                continue
            first_id, first_uid, first_ordinal, first_text, first_path = next(iter(variants.values()))
            severity = Severity.WARNING if grup in {"BOOK", "DIAL"} else Severity.INFO
            confidence = 0.7 if grup == "BOOK" else 0.45
            examples = [
                {
                    "record_id": record_id,
                    "record_uid": record_uid,
                    "translation": text,
                    "file_path": file_path,
                }
                for record_id, record_uid, _ordinal, text, file_path in list(variants.values())[:8]
            ]
            yield Issue(
                record_id=first_id,
                record_uid=first_uid,
                record_ordinal=first_ordinal,
                file_path=first_path,
                analyzer=self.name,
                rule_id="inconsistent_translation",
                severity=severity,
                category=IssueCategory.CONSISTENCY,
                message=f"Один и тот же оригинал ({grup}.{champ}) переведён по-разному",
                original_text=original,
                translated_text=first_text,
                original_fragment=original[:160],
                confidence=confidence,
                source="cross-record",
                evidence=["translation"],
                context={"variants": examples, "variant_count": len(variants)},
            )
