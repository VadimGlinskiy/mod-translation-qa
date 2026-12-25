from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import AutofixLevel, EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import (
    in_ranges,
    mask_tags_and_placeholders,
    protected_ranges,
    tokenize_words,
)

_SPELLING_CATEGORIES = {"TYPOS", "SPELLING"}


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


def _allowed(context: AnalyzerContext, token: str) -> bool:
    parts = [p for p in re.split(r"[\s\-]+", token.replace("’", "'")) if p]
    for part in parts:
        cleaned = part.strip(".,!?;:()[]«»\"")
        if not cleaned:
            continue
        if context.dictionaries.is_allowed_word(cleaned):
            continue
        if any(
            context.dictionaries.is_allowed_word(info.normal_form)
            for info in context.morph.parse(cleaned)
            if info.normal_form
        ):
            continue
        hunspell = context.services.hunspell
        if hunspell.available and hunspell.lookup(cleaned):
            continue
        if "-" in token and not hunspell.available:
            continue
        return False
    return True


def _introduces_forbidden_glyph(fragment: str, replacement: str, forbidden: set[str]) -> bool:
    if not forbidden:
        return False
    return any(ch in forbidden and ch not in fragment for ch in replacement)


class SpellingAnalyzer(BaseAnalyzer):
    name = "spelling"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = _kind(record, context)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip():
            return
        placeholder_patterns = context.profile.rules.placeholder_patterns
        protected = protected_ranges(text, placeholder_patterns)
        flagged: set[tuple[int, int]] = set()
        use_lt = bool(self.option("use_language_tool", True))
        use_hunspell = bool(self.option("use_hunspell", True))

        if use_lt:
            masked = mask_tags_and_placeholders(text, placeholder_patterns)
            for match in context.services.language_tool.check(masked):
                category = str(getattr(match, "category", ""))
                rule_id = str(getattr(match, "rule_id", ""))
                if category not in _SPELLING_CATEGORIES and "SPELL" not in rule_id.upper():
                    continue
                start = int(match.offset)
                end = start + int(match.error_length)
                if in_ranges(start, protected):
                    continue
                fragment = text[start:end].strip()
                if (
                    not fragment
                    or _allowed(context, fragment)
                    or context.dictionaries.is_excepted("spelling", "lt_spelling", text, fragment)
                ):
                    continue
                if re.search(r"[A-Za-z]", fragment) and not re.search(r"[А-Яа-яЁё]", fragment):
                    continue
                replacements = list(getattr(match, "replacements", []) or [])
                forbidden = set(context.profile.rules.forbidden_glyphs)
                if replacements and ("ё" in forbidden or "Ё" in forbidden) and all(
                    r.replace("ё", "е").replace("Ё", "Е").casefold()
                    == fragment.replace("ё", "е").replace("Ё", "Е").casefold()
                    for r in replacements
                ):
                    continue
                if replacements and forbidden and all(
                    _introduces_forbidden_glyph(fragment, r, forbidden) for r in replacements
                ):
                    continue
                flagged.add((start, end))
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="lt_spelling",
                    severity=Severity.WARNING,
                    category=IssueCategory.SPELLING,
                    message=f"Орфография: {getattr(match, 'message', '')}".strip(),
                    original_fragment=fragment,
                    suggestion=replacements[0] if replacements else None,
                    fragment_start=start,
                    fragment_end=end,
                    confidence=0.8,
                    autofix_level=AutofixLevel.REVIEW if replacements else AutofixLevel.NONE,
                    source="LanguageTool",
                )

        if use_hunspell and context.services.hunspell.available:
            masked = mask_tags_and_placeholders(text, placeholder_patterns)
            for token in tokenize_words(masked):
                if token.start < 0 or token.end <= token.start:
                    continue
                if any(token.start < end and start < token.end for start, end in flagged):
                    continue
                word = token.text
                if len(word) < 3 or word.isdigit():
                    continue
                if not any(ch.isalpha() for ch in word):
                    continue
                if context.dictionaries.is_excepted(
                    "spelling", "hunspell_unknown_word", text, word
                ):
                    continue
                if re.search(r"[A-Za-z]", word) and not re.search(r"[А-Яа-яЁё]", word):
                    continue
                if _allowed(context, word):
                    continue
                if context.services.hunspell.lookup(word):
                    continue
                if "е" in word and context.services.hunspell.lookup(word.replace("е", "ё")):
                    continue
                if word.isupper() and len(word) > 2:
                    continue
                suggestions = context.services.hunspell.suggest(word, 3)
                if suggestions and all(
                    s.replace("ё", "е").casefold() == word.replace("ё", "е").casefold()
                    for s in suggestions
                ):
                    continue
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="hunspell_unknown_word",
                    severity=Severity.INFO,
                    category=IssueCategory.SPELLING,
                    message=f"Слово не найдено в словаре Hunspell: «{word}»",
                    original_fragment=word,
                    suggestion=suggestions[0] if suggestions else None,
                    fragment_start=token.start,
                    fragment_end=token.end,
                    confidence=0.5,
                    autofix_level=AutofixLevel.REVIEW if suggestions else AutofixLevel.NONE,
                    source="Hunspell",
                    context={"suggestions": suggestions},
                )
