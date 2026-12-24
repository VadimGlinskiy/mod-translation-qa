from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import (
    AutofixLevel,
    EetRecord,
    Issue,
    IssueCategory,
    RecordKind,
    Severity,
)
from mod_translation_qa.parsers.format_tokens import placeholder_tokens, tag_counter

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SPACE_PUNCT_RE = re.compile(r"[ \t]+([!?])")


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)



class TechnicalAnalyzer(BaseAnalyzer):
    name = "technical"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        rules = context.profile.rules
        kind = _kind(record, context)
        if kind == RecordKind.HEADER:
            return
        if kind == RecordKind.SCRIPT:
            return
        if record.trad_tag_start < 0:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="missing_traduit_field",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message="В записи отсутствует поле TRADUIT",
            )
            return

        text = record.translation
        if not text.strip():
            status = record.status.strip()
            should_report = status.lstrip("-").isdigit() and int(status) in rules.empty_translation_statuses
            if record.original.strip() and should_report:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="empty_translation",
                    severity=Severity.WARNING,
                    category=IssueCategory.TECHNICAL,
                    message=f"Пустой перевод при STATUS={status}",
                    source="eet",
                )
            return

        if not record.original.strip():
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="translation_without_original",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message="Есть перевод, но пуст ORIGINAL",
            )

        if rules.placeholder_patterns:
            expected = placeholder_tokens(record.original, rules.placeholder_patterns)
            actual = placeholder_tokens(text, rules.placeholder_patterns)
            expected_cf = Counter(x.casefold() for x in expected)
            actual_cf = Counter(x.casefold() for x in actual)
            missing = expected_cf - actual_cf
            extra = actual_cf - expected_cf
            if missing or extra:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="placeholder_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message=(
                        "Не совпадают плейсхолдеры: "
                        f"потеряны {dict(missing) or '{}'}, лишние {dict(extra) or '{}'}"
                    ),
                    original_fragment=" ".join(expected),
                    context={"missing": dict(missing), "extra": dict(extra)},
                )
            elif expected != actual:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="placeholder_case_or_order",
                    severity=Severity.INFO,
                    category=IssueCategory.TECHNICAL,
                    message="Плейсхолдеры совпадают без учёта регистра, но отличаются регистром или порядком",
                    original_fragment=" ".join(expected),
                    suggestion=" ".join(actual),
                    confidence=0.7,
                )

        if kind == RecordKind.BOOK_TEXT or rules.check_tags_all:
            expected_tags = tag_counter(record.original)
            actual_tags = tag_counter(text)
            if expected_tags != actual_tags:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="tag_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадают HTML/форматные теги",
                    context={
                        "missing": dict(expected_tags - actual_tags),
                        "extra": dict(actual_tags - expected_tags),
                    },
                )

        for offset, char in enumerate(text):
            if char in rules.forbidden_glyphs:
                replacement = rules.glyph_replacements.get(char)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="forbidden_glyph",
                    severity=Severity.WARNING,
                    category=IssueCategory.TECHNICAL,
                    message=f"Запрещённый для шрифта игры символ {char!r}",
                    original_fragment=char,
                    suggestion=replacement,
                    fragment_start=offset,
                    fragment_end=offset + 1,
                    confidence=0.9,
                    autofix_level=AutofixLevel.REVIEW if replacement else AutofixLevel.NONE,
                    source="profile",
                    evidence=["game_rules.yaml"],
                )

        if rules.check_cp1251:
            try:
                text.encode(rules.charset)
            except UnicodeEncodeError as exc:
                bad = text[exc.start : exc.end] or text[exc.start]
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="charset_error",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message=f"Символ {bad!r} нельзя закодировать в {rules.charset}",
                    original_fragment=bad,
                    fragment_start=exc.start,
                    fragment_end=exc.end,
                )

        for match in _CONTROL_RE.finditer(text):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="control_character",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message=f"Управляющий символ U+{ord(match.group(0)):04X}",
                original_fragment=match.group(0),
                fragment_start=match.start(),
                fragment_end=match.end(),
            )

        for match in _SPACE_PUNCT_RE.finditer(text):
            punct = match.group(1)
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="space_before_punctuation",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=f"Лишний пробел перед «{punct}»",
                original_fragment=match.group(0),
                suggestion=punct,
                fragment_start=match.start(),
                fragment_end=match.end(),
                confidence=0.99,
                autofix_level=AutofixLevel.SAFE,
            )

        if record.status and not re.fullmatch(r"-?\d+", record.status):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="invalid_status",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=f"Некорректный STATUS: {record.status!r}",
            )
