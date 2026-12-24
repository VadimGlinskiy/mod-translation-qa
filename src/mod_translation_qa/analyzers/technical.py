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
from mod_translation_qa.parsers.format_tokens import html_tag_names, placeholder_tokens, tag_counter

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

        expected = placeholder_tokens(record.original, rules.placeholder_patterns)
        actual = placeholder_tokens(text, rules.placeholder_patterns)
        expected_counts = Counter(expected)
        actual_counts = Counter(actual)
        missing = expected_counts - actual_counts
        extra = actual_counts - expected_counts
        if missing or extra:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="placeholder_mismatch",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message=(
                    "Не совпадают форматные метки: "
                    f"потеряны {dict(missing) or '{}'}, лишние {dict(extra) or '{}'}"
                ),
                original_fragment=" ".join(expected),
                context={"missing": dict(missing), "extra": dict(extra)},
            )
        if kind == RecordKind.BOOK_TEXT or rules.check_tags_all:
            expected_tags = tag_counter(record.original)
            actual_tags = tag_counter(text)
            if expected_tags != actual_tags:
                context = {
                    "missing": dict(expected_tags - actual_tags),
                    "extra": dict(actual_tags - expected_tags),
                }
                if rules.html_tags:
                    allowed_tags = {tag.upper() for tag in rules.html_tags}
                    original_unsupported = Counter(
                        name for name in html_tag_names(record.original) if name not in allowed_tags
                    )
                    translated_unsupported = Counter(
                        name for name in html_tag_names(text) if name not in allowed_tags
                    )
                    unsupported_added = translated_unsupported - original_unsupported
                    if unsupported_added:
                        context["unsupported_added_tags"] = dict(unsupported_added)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="tag_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадают HTML-теги или форматирование текста",
                    context=context,
                )

        if rules.control_markers:
            marker_values = tuple(dict.fromkeys(rules.control_markers))
            expected_markers = Counter(
                {marker: record.original.count(marker) for marker in marker_values if marker in record.original}
            )
            actual_markers = Counter(
                {marker: text.count(marker) for marker in marker_values if marker in text}
            )
            missing_markers = expected_markers - actual_markers
            extra_markers = actual_markers - expected_markers
            if missing_markers or extra_markers:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="control_marker_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадает количество управляющих меток",
                    original_fragment=" ".join(expected_markers),
                    context={"missing": dict(missing_markers), "extra": dict(extra_markers)},
                )

        if rules.preserve_line_breaks:
            original_breaks = record.original.count("\n")
            translation_breaks = text.count("\n")
            if original_breaks != translation_breaks:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="line_break_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадает количество переносов строк",
                    context={"original": original_breaks, "translation": translation_breaks},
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
