from __future__ import annotations

from collections.abc import Iterable
import re

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import AutofixLevel, EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import (
    in_ranges,
    mask_tags_and_placeholders,
    protected_ranges,
)

_GRAMMAR_CATEGORIES = {"GRAMMAR", "PUNCTUATION"}
_STYLE_CATEGORIES = {"STYLE", "REDUNDANCY", "TYPOGRAPHY", "CASING", "MISC"}


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class GrammarAnalyzer(BaseAnalyzer):
    name = "grammar"

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = _kind(record, context)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip():
            return
        placeholder_patterns = context.profile.rules.placeholder_patterns
        masked = mask_tags_and_placeholders(text, placeholder_patterns)
        protected = protected_ranges(text, placeholder_patterns)
        seen: set[tuple[int, int, str]] = set()
        for match in context.services.language_tool.check(masked):
            category = str(getattr(match, "category", ""))
            rule_id = str(getattr(match, "rule_id", ""))
            if category not in _GRAMMAR_CATEGORIES and category not in _STYLE_CATEGORIES:
                continue
            start = int(match.offset)
            end = start + int(match.error_length)
            key = (start, end, rule_id)
            overlaps_protected = any(
                (start < protected_end and protected_start < end)
                or protected_start <= start < protected_end
                for protected_start, protected_end in protected
            )
            if key in seen or overlaps_protected or in_ranges(start, protected):
                continue
            fragment = text[start:end]
            if context.dictionaries.is_excepted("grammar", rule_id, text, fragment):
                continue
            known_fragment = fragment.strip(" \t\r\n.,!?;:()[]{}«»\"'“”")
            if context.dictionaries.is_allowed_word(known_fragment):
                continue
            replacements = list(getattr(match, "replacements", []) or [])
            forbidden = set(context.profile.rules.forbidden_glyphs)
            if replacements and forbidden and all(
                any(ch in forbidden and ch not in fragment for ch in r) for r in replacements
            ):
                continue
            if rule_id.upper() in {"SKLONENIJE_NUM_NN", "ADJECTIVE_NOUN_AGREEMENT"}:
                frag_words = [w for w in re.findall(r"[А-Яа-яЁёA-Za-z\-]+", known_fragment) if w]
                if any(
                    context.dictionaries.is_allowed_word(w)
                    or any(
                        context.dictionaries.is_allowed_word(info.normal_form)
                        for info in context.morph.parse(w)
                        if info.normal_form
                    )
                    for w in frag_words
                ):
                    continue
            seen.add(key)
            is_grammar = category in _GRAMMAR_CATEGORIES
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id=f"lt_{rule_id.lower()}",
                severity=Severity.WARNING if is_grammar else Severity.INFO,
                category=IssueCategory.GRAMMAR if is_grammar else IssueCategory.STYLE,
                message=f"{getattr(match, 'message', rule_id)}".strip(),
                original_fragment=fragment,
                suggestion=replacements[0] if replacements else None,
                fragment_start=start,
                fragment_end=end,
                confidence=0.8 if is_grammar else 0.6,
                autofix_level=AutofixLevel.REVIEW if replacements else AutofixLevel.NONE,
                source="LanguageTool",
                context={"rule_id": rule_id, "replacements": replacements[:5]},
            )
