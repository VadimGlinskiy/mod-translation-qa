from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

from mod_translation_qa.core.exceptions import DictionaryError
from mod_translation_qa.dictionaries.proper_names import ProperNameEntry
from mod_translation_qa.dictionaries.terminology import TerminologyEntry
from mod_translation_qa.profiles.base import Profile

_WORD_SPLIT = re.compile(r"[^A-Za-zА-Яа-яЁё'’\-]+")


@dataclass(frozen=True, slots=True)
class TermMatch:
    entry: TerminologyEntry
    start: int
    end: int
    text: str


def _boundary(source: str) -> str:
    parts = [re.escape(p) for p in source.split()]
    body = r"\s+".join(parts)
    return rf"(?<![A-Za-zА-Яа-яЁё0-9]){body}(?![A-Za-zА-Яа-яЁё0-9])"


class DictionaryManager:
    def __init__(self, profile: Profile, context: ProjectContext | None = None) -> None:
        self.profile = profile
        self.project_context = context
        self.terminology = profile.terminology
        self.proper_names = profile.proper_names
        self.exceptions = profile.exceptions
        if context is not None:
            from mod_translation_qa.context import merge_context

            merged = merge_context(profile.terminology.terms, context)
        else:
            merged = list(profile.terminology.terms)
        self._terms = sorted(
            merged,
            key=lambda t: (len(t.source), t.source),
            reverse=True,
        )
        self._name_forms: dict[str, tuple[ProperNameEntry, str]] = {}
        for name in self.proper_names.names:
            self._name_forms.setdefault(name.canonical.casefold(), (name, "nomn"))
            for case, form in name.forms.items():
                self._name_forms.setdefault(form.casefold(), (name, case))
            for variant in name.allowed_variants:
                self._name_forms.setdefault(variant.casefold(), (name, "nomn"))
        self._allowed_words: set[str] = {w.casefold() for w in self.exceptions.allowed_words}
        for name in self.proper_names.names:
            self._allowed_words.update(w.casefold() for w in name.all_forms())
        for term in self.terminology.terms:
            for target in term.all_targets():
                self._allowed_words.update(
                    token.casefold() for token in _WORD_SPLIT.split(target) if len(token) > 2
                )
        self._exception_regexes: list[tuple[str, re.Pattern[str], str]] = []
        for entry in self.exceptions.entries:
            try:
                self._exception_regexes.append((entry.scope, re.compile(entry.pattern), entry.note))
            except re.error as exc:
                raise DictionaryError(f"Invalid exception regex {entry.pattern!r}: {exc}") from exc

    @cached_property
    def _term_regex(self) -> re.Pattern[str] | None:
        if not self._terms:
            return None
        alternatives = []
        for i, term in enumerate(self._terms):
            flags = 0 if term.case_sensitive else re.IGNORECASE
            # Inline flags keep one combined pattern while respecting per-term case.
            prefix = "" if term.case_sensitive else "(?i:"
            suffix = "" if term.case_sensitive else ")"
            alternatives.append(f"(?P<T{i}>{prefix}{_boundary(term.source)}{suffix})")
        return re.compile("|".join(alternatives))

    def is_allowed_word(self, word: str) -> bool:
        return word.casefold() in self._allowed_words

    def name_info(self, token: str) -> tuple[ProperNameEntry, str] | None:
        return self._name_forms.get(token.casefold())

    def terminology_matches(self, text: str, grup: str = "", champ: str = "") -> list[TermMatch]:
        regex = self._term_regex
        if regex is None or not text:
            return []
        result: list[TermMatch] = []
        for match in regex.finditer(text):
            if match.lastgroup is None:
                continue
            index = int(match.lastgroup[1:])
            entry = self._terms[index]
            if not entry.applies_to(grup, champ):
                continue
            if any(re.search(p, text, re.IGNORECASE) for p in entry.exclude_patterns):
                continue
            result.append(TermMatch(entry=entry, start=match.start(), end=match.end(), text=match.group(0)))
        return result

    def term_for_source(self, source: str) -> TerminologyEntry | None:
        normalized = " ".join(source.casefold().split())
        for term in self._terms:
            if " ".join(term.source.casefold().split()) == normalized:
                return term
        return None

    def is_excepted(self, analyzer: str, rule_id: str, text: str, fragment: str = "") -> bool:
        haystack = fragment or text
        for scope, regex, _note in self._exception_regexes:
            if scope not in {"all", analyzer, rule_id}:
                continue
            if regex.search(haystack) or regex.search(text):
                return True
        return False

    @property
    def style_cliches(self) -> list[str]:
        return self.exceptions.style_cliches
