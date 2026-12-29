from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

from mod_translation_qa.core.exceptions import DictionaryError
from mod_translation_qa.core.source_priority import PRIORITY_ORDER
from mod_translation_qa.dictionaries.proper_names import ProperNameEntry
from mod_translation_qa.dictionaries.terminology import TerminologyEntry
from mod_translation_qa.parsers.text_normalizer import norm_text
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
            reference_pairs = context.reference_pairs
        else:
            merged = list(profile.terminology.terms)
            reference_pairs = []
        self._terms = sorted(
            merged,
            key=lambda t: (len(t.source), t.source),
            reverse=True,
        )
        self._name_forms: dict[
            str, list[tuple[ProperNameEntry | TerminologyEntry, str]]
        ] = {}

        def add_name_form(
            word: str, entry: ProperNameEntry | TerminologyEntry, case: str
        ) -> None:
            if not word:
                return
            matches = self._name_forms.setdefault(word.casefold(), [])
            item = (entry, case)
            if item not in matches:
                matches.append(item)

        for name in self.proper_names.names:
            add_name_form(name.canonical, name, "nomn")
            for case, form in name.forms.items():
                add_name_form(form, name, case)
            for variant in name.allowed_variants:
                add_name_form(variant, name, "nomn")
        for term in self._terms:
            if term.groups or term.champs:
                continue
            if not (term.gender or term.animacy or term.indeclinable or term.forms):
                continue
            add_name_form(term.target, term, "nomn")
            for case, form in term.forms.items():
                add_name_form(form, term, case)
            for variant in term.variants:
                add_name_form(variant, term, "nomn")
        self._allowed_words: set[str] = {w.casefold() for w in self.exceptions.allowed_words}

        def add_allowed_text(value: str) -> None:
            if not value:
                return
            self._allowed_words.add(value.casefold())
            for token in _WORD_SPLIT.split(value):
                if token:
                    self._allowed_words.add(token.casefold())
                    self._allowed_words.update(
                        part.casefold() for part in re.split(r"[-'’]+", token) if part
                    )

        for name in self.proper_names.names:
            for form in name.all_forms():
                add_allowed_text(form)
        for term in self._terms:
            for target in term.all_targets():
                add_allowed_text(target)
        self._exception_regexes: list[tuple[str, re.Pattern[str], str]] = []
        for entry in self.exceptions.entries:
            try:
                self._exception_regexes.append((entry.scope, re.compile(entry.pattern), entry.note))
            except re.error as exc:
                raise DictionaryError(f"Invalid exception regex {entry.pattern!r}: {exc}") from exc
        self._reference_pairs: dict[tuple[str, str, str], list] = {}
        for pair in reference_pairs:
            key = (
                pair.group.casefold(),
                pair.champ.casefold(),
                norm_text(pair.original).casefold(),
            )
            self._reference_pairs.setdefault(key, []).append(pair)
        self._bdd_lore_index = self._build_bdd_lore_index(reference_pairs)

    @cached_property
    def _term_regex(self) -> re.Pattern[str] | None:
        if not self._terms:
            return None
        alternatives = []
        sources: dict[str, str] = {}
        for term in self._terms:
            sources.setdefault(" ".join(term.source.casefold().split()), term.source)
        for i, source in enumerate(sources.values()):
            alternatives.append(f"(?P<T{i}>{_boundary(source)})")
        return re.compile("|".join(alternatives), re.IGNORECASE)

    def is_allowed_word(self, word: str) -> bool:
        return word.casefold() in self._allowed_words

    def add_document_proper_names(self, records) -> None:
        """Harvest project entity names and confirmed glossary candidates (QA-B05)."""
        from mod_translation_qa.dictionaries.project_dict import collect_project_dictionary_candidates

        record_list = list(records)
        glossary_terms = [t.target for t in self._terms if t.target]
        candidates = collect_project_dictionary_candidates(record_list, glossary_terms=glossary_terms)
        self._project_candidates = candidates
        for token in candidates.confirmed:
            self._allowed_words.add(token)

        name_groups = {"NPC_", "RACE", "CELL", "WRLD", "FACT", "CREA", "LCTN", "CLAS"}
        for rec in record_list:
            ident = getattr(rec, "identity", None)
            if ident is None or ident.grup not in name_groups or ident.champ not in {"FULL", "FNAM"}:
                continue
            trad = (getattr(rec, "translation", "") or "").strip()
            if not trad:
                continue
            min_len = 2 if ident.grup == "NPC_" else 3
            for token in _WORD_SPLIT.split(trad):
                if len(token) >= min_len and token[0].isupper() and re.search(r"[А-Яа-яЁё]", token):
                    self._allowed_words.add(token.casefold())

    def name_info(
        self, token: str
    ) -> tuple[ProperNameEntry | TerminologyEntry, str] | None:
        matches = self.name_infos(token)
        return matches[0] if matches else None

    def name_infos(
        self, token: str
    ) -> tuple[tuple[ProperNameEntry | TerminologyEntry, str], ...]:
        return tuple(self._name_forms.get(token.casefold(), ()))

    def terminology_matches(self, text: str, grup: str = "", champ: str = "") -> list[TermMatch]:
        regex = self._term_regex
        if regex is None or not text:
            return []
        result: list[TermMatch] = []
        sources = list(
            dict.fromkeys(" ".join(term.source.casefold().split()) for term in self._terms)
        )
        for match in regex.finditer(text):
            if match.lastgroup is None:
                continue
            index = int(match.lastgroup[1:])
            source_key = sources[index]
            candidates = [
                term
                for term in self._terms
                if " ".join(term.source.casefold().split()) == source_key
                and term.applies_to(grup, champ)
                and (
                    not term.case_sensitive
                    or " ".join(match.group(0).split()) == " ".join(term.source.split())
                )
                and not any(re.search(p, text, re.IGNORECASE) for p in term.exclude_patterns)
            ]
            if not candidates:
                continue
            best_priority = min(
                PRIORITY_ORDER.get(term.priority, len(PRIORITY_ORDER)) for term in candidates
            )
            candidates = [
                term
                for term in candidates
                if PRIORITY_ORDER.get(term.priority, len(PRIORITY_ORDER)) == best_priority
            ]
            best_specificity = max(len(term.groups) + len(term.champs) for term in candidates)
            entry = next(
                term
                for term in candidates
                if len(term.groups) + len(term.champs) == best_specificity
            )
            result.append(TermMatch(entry=entry, start=match.start(), end=match.end(), text=match.group(0)))
        return result

    def term_for_source(self, source: str) -> TerminologyEntry | None:
        normalized = " ".join(source.casefold().split())
        for term in self._terms:
            if " ".join(term.source.casefold().split()) == normalized:
                return term
        return None

    _LORE_GROUPS = frozenset({
        "NPC_", "FACT", "LCTN", "CELL", "WRLD", "REGN", "RACE", "CLAS", "BSGN",
        "CREA", "WEAP", "ARMO", "ALCH", "ENCH", "SPEL", "SHOU", "PERK", "AMMO",
        "BOOK", "INGR", "MGEF",
    })
    _PROPER_SINGLE_GROUPS = frozenset({"WRLD", "LCTN", "REGN", "BSGN"})
    _LORE_WORD_RE = re.compile(r"[A-Za-z0-9]+")
    _LORE_STOP_TERMS = frozenset({"player class", "default", "a note", "the note"})

    def _build_bdd_lore_index(
        self, reference_pairs: list
    ) -> dict[str, list[tuple[tuple[str, ...], TerminologyEntry]]]:
        """Build a fast first-word inverted index of unambiguous lore terms from bdd.sqlite."""
        existing = {" ".join(t.source.casefold().split()) for t in self._terms}
        by_source: dict[str, set[str]] = {}
        meta: dict[str, tuple[str, str, str]] = {}
        for pair in reference_pairs:
            if getattr(pair, "source_kind", "") != "bdd" or not getattr(pair, "confirmed", False):
                continue
            grup = str(getattr(pair, "group", "") or "").upper()
            champ = str(getattr(pair, "champ", "") or "").upper()
            if champ not in {"FULL", "FNAM"} or grup not in self._LORE_GROUPS:
                continue
            orig = " ".join(str(getattr(pair, "original", "") or "").split())
            trad = " ".join(str(getattr(pair, "translation", "") or "").split())
            if not orig or not trad or not re.search(r"[А-Яа-яЁё]", trad):
                continue
            words = self._LORE_WORD_RE.findall(orig)
            if not words:
                continue
            is_lore = (len(words) >= 2 and len(orig) >= 6) or (
                len(words) == 1
                and grup in self._PROPER_SINGLE_GROUPS
                and len(orig) >= 6
                and orig[0].isupper()
                and orig.isalpha()
            )
            if not is_lore:
                continue
            key = orig.casefold()
            if key in existing or key in self._LORE_STOP_TERMS:
                continue
            by_source.setdefault(key, set()).add(trad)
            meta.setdefault(key, (grup, champ, orig))
        index: dict[str, list[tuple[tuple[str, ...], TerminologyEntry]]] = {}
        for key, translations in by_source.items():
            if len(translations) != 1:
                continue
            grup, champ, orig = meta[key]
            target = next(iter(translations))
            tokens = tuple(w.casefold() for w in self._LORE_WORD_RE.findall(orig))
            if not tokens:
                continue
            entry = TerminologyEntry(
                source=orig,
                target=target,
                origin=f"bdd:{grup}.{champ}",
                priority="bdd",
                match_forms=True,
            )
            index.setdefault(tokens[0], []).append((tokens, entry))
        for bucket in index.values():
            bucket.sort(key=lambda item: (-len(item[0]), -len(item[1].source)))
        return index

    def bdd_lore_matches(self, text: str) -> list[TermMatch]:
        """Match unambiguous BDD lore terms inside text (longest-first, non-overlapping)."""
        if not self._bdd_lore_index or not text:
            return []
        matches = list(self._LORE_WORD_RE.finditer(text))
        if not matches:
            return []
        lower_tokens = [m.group(0).casefold() for m in matches]
        result: list[TermMatch] = []
        used_until = -1
        for i, tok in enumerate(lower_tokens):
            if i < used_until:
                continue
            bucket = self._bdd_lore_index.get(tok)
            if not bucket:
                continue
            for seq, entry in bucket:
                n = len(seq)
                if i + n > len(lower_tokens):
                    continue
                if tuple(lower_tokens[i : i + n]) != seq:
                    continue
                start = matches[i].start()
                end = matches[i + n - 1].end()
                result.append(TermMatch(entry=entry, start=start, end=end, text=text[start:end]))
                used_until = i + n
                break
        return result

    def reference_pairs_for(self, original: str, grup: str, champ: str) -> list:
        key = (grup.casefold(), champ.casefold(), norm_text(original).casefold())
        candidates = self._reference_pairs.get(key, [])
        if not candidates:
            return []
        best_priority = min(PRIORITY_ORDER.get(pair.priority, len(PRIORITY_ORDER)) for pair in candidates)
        return sorted(
            (pair for pair in candidates if PRIORITY_ORDER.get(pair.priority, len(PRIORITY_ORDER)) == best_priority),
            key=lambda pair: (-pair.count, pair.translation.casefold()),
        )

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
