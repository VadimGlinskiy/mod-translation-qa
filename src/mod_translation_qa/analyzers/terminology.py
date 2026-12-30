from __future__ import annotations

import re
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.dictionaries.terminology import TerminologyEntry
from mod_translation_qa.parsers.text_normalizer import norm_text


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


def _contains_sequence(haystack: list[str], needle: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    first = needle[0]
    for index in range(len(haystack) - len(needle) + 1):
        if haystack[index] == first and haystack[index : index + len(needle)] == needle:
            return True
    return False


def _boundary(text: str) -> str:
    return rf"(?<![A-Za-zА-Яа-яЁё0-9]){re.escape(text)}(?![A-Za-zА-Яа-яЁё0-9])"


def _surface_words(text: str) -> list[str]:
    return re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", text.casefold().replace("ё", "е"))


_DERIVATIONAL_SUFFIX_RE = re.compile(
    r"^(?:[аяуоеиыю]|ом|ем|ой|ей|ым|им|ов|ев|ам|ям|ах|ях|ами|ями|(?:ск|ов|ев|ин|енн|н)[а-яё]{0,3})$"
)


_RU_INFLECTION_ENDINGS = frozenset({
    "",
    "а", "я", "у", "ю", "о", "е", "и", "ы", "ь",
    "ом", "ем", "ой", "ей", "ам", "ям", "ах", "ях", "ов", "ев", "ым", "им",
    "ая", "яя", "ую", "юю", "ое", "ее", "ые", "ие", "ый", "ий", "ых", "их",
    "ья", "ью", "ьи", "ье", "ьей", "ьим",
    "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими", "ьем", "ьям", "ьях", "ьями",
})


def _words_roughly_match(actual: str, target: str) -> bool:
    """Match exact word or Russian inflectional variant (e.g. Воронья/Воронью, Скала/Скалу)."""
    if actual == target:
        return True
    if len(target) < 4 or len(actual) < 4:
        return False
    prefix_len = 0
    for a_ch, t_ch in zip(actual, target):
        if a_ch != t_ch:
            break
        prefix_len += 1
    min_stem = max(3, min(len(target), len(actual)) - 3)
    if prefix_len < min_stem or abs(len(actual) - len(target)) > 3:
        return False
    return actual[prefix_len:] in _RU_INFLECTION_ENDINGS and target[prefix_len:] in _RU_INFLECTION_ENDINGS


def _contains_fuzzy_sequence(haystack: list[str], needle: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    for index in range(len(haystack) - len(needle) + 1):
        if all(_words_roughly_match(haystack[index + j], needle[j]) for j in range(len(needle))):
            return True
    return False


def _matches_single_word_stem(translation_words: list[str], target_word: str) -> bool:
    """Match exact lemma/surface, Russian case endings on rare proper nouns (Истмарк -> Истмарка), or derivational adjectives."""
    if target_word in translation_words:
        return True
    if len(target_word) < 4:
        return False
    for word in translation_words:
        if word.startswith(target_word) and _DERIVATIONAL_SUFFIX_RE.match(word[len(target_word) :]):
            return True
    return False


class TerminologyAnalyzer(BaseAnalyzer):
    name = "terminology"

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._variant_sequences: dict[tuple[str, str, bool], list[str]] = {}
        self._forbidden_counts: dict[tuple[str, str], int] = {}

    def _sequences(self, entry: TerminologyEntry, variant: str, context: AnalyzerContext) -> list[str]:
        key = (entry.source, variant, entry.match_forms)
        cached = self._variant_sequences.get(key)
        if cached is None:
            if entry.match_forms:
                cached = context.morph.lemmas(variant)
            else:
                cached = _surface_words(variant)
            self._variant_sequences[key] = cached
        return cached

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        kind = _kind(record, context)
        if kind in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        text = record.translation
        if not text.strip() or not record.original.strip():
            return
        min_source = int(self.option("min_source_length", 2))
        translation_lemmas = [w.replace("ё", "е") for w in context.morph.lemmas(text)]
        translation_surfaces = _surface_words(text)
        term_matches = context.dictionaries.terminology_matches(
            record.original, record.identity.grup, record.identity.champ
        )
        seen_missing: set[tuple[str, str]] = set()
        for match in term_matches:
            entry = match.entry
            if len(entry.source) < min_source:
                continue
            variants = entry.all_targets()
            matched_variant = None
            for variant in variants:
                translation_words = translation_lemmas if entry.match_forms else translation_surfaces
                variant_lemmas = self._sequences(entry, variant, context)
                variant_surfaces = _surface_words(variant)
                if _contains_sequence(translation_words, variant_lemmas) or _contains_sequence(
                    translation_surfaces, variant_surfaces
                ):
                    matched_variant = variant
                    break
                if entry.match_forms and len(variant_surfaces) == 1:
                    # pymorphy3 can mis-lemmatize unknown proper nouns (e.g. Кимер -> кимера),
                    # and Russian adjectives derive from race/place nouns (Двемер -> двемерский).
                    stem = variant_surfaces[0]
                    if _matches_single_word_stem(translation_lemmas, stem) or _matches_single_word_stem(
                        translation_surfaces, stem
                    ):
                        matched_variant = variant
                        break
            if matched_variant is not None:
                continue
            forbidden_hit = None
            for forbidden in entry.forbidden:
                regex = re.compile(_boundary(forbidden), re.IGNORECASE)
                found = regex.search(text)
                if found:
                    forbidden_hit = (forbidden, found)
                    key = (entry.source, forbidden)
                    self._forbidden_counts[key] = self._forbidden_counts.get(key, 0) + 1
                    break
            if forbidden_hit is not None:
                forbidden, found = forbidden_hit
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="forbidden_term_variant",
                    severity=Severity.WARNING,
                    category=IssueCategory.TERMINOLOGY,
                    message=(
                        f"Для термина «{entry.source}» используется запрещённый вариант "
                        f"«{forbidden}» вместо «{entry.target}»"
                    ),
                    original_fragment=found.group(0),
                    suggestion=entry.target,
                    fragment_start=found.start(),
                    fragment_end=found.end(),
                    confidence=0.85,
                    source=entry.origin,
                    evidence=[entry.origin],
                    context={"source_term": entry.source, "approved": variants},
                )
            else:
                dedup_key = (entry.source.casefold(), entry.target.casefold())
                if dedup_key in seen_missing:
                    continue
                seen_missing.add(dedup_key)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="missing_approved_term",
                    severity=Severity.WARNING,
                    category=IssueCategory.TERMINOLOGY,
                    message=(
                        f"В оригинале есть термин «{match.text}», "
                        f"но в переводе нет утверждённого варианта «{entry.target}»"
                    ),
                    original_fragment=match.text,
                    suggestion=entry.target,
                    confidence=0.6,
                    source=entry.origin,
                    evidence=[entry.origin],
                    context={
                        "source_term": entry.source,
                        "approved": variants,
                        "original_span": [match.start, match.end],
                    },
                )
        if not term_matches:
            reference_pairs = context.dictionaries.reference_pairs_for(
                record.original, record.identity.grup, record.identity.champ
            )
            reference_translations = list(
                dict.fromkeys(pair.translation for pair in reference_pairs)
            )
            current_translation = norm_text(record.translation).casefold()
            if reference_translations and current_translation not in {
                norm_text(value).casefold() for value in reference_translations
            }:
                source_kind = reference_pairs[0].source_kind
                confirmed = len(reference_translations) == 1 and all(
                    pair.confirmed for pair in reference_pairs
                )
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id=f"{source_kind}_translation_hint",
                    severity=Severity.INFO,
                    category=IssueCategory.TERMINOLOGY,
                    message=(
                        f"В базе {('1С' if source_kind == 'bdd' else 'переводов прошлых модов')} "
                        f"есть вариант для этого же исходного текста; сверьте его с контекстом"
                    ),
                    original_fragment=record.original[:160],
                    suggestion=reference_translations[0] if confirmed else None,
                    confidence=0.55 if confirmed else 0.35,
                    source=reference_pairs[0].origin,
                    evidence=sorted({pair.origin for pair in reference_pairs}),
                    context={
                        "reference_source": source_kind,
                        "reference_translations": reference_translations[:8],
                        "confirmed_pair": confirmed,
                        "reference_counts": {
                            pair.translation: pair.count for pair in reference_pairs[:8]
                        },
                    },
                )
        # Lore-term substring verification from bdd.sqlite (all 6 games).
        covered_spans = [(m.start, m.end) for m in term_matches]
        orig_norm = " ".join(record.original.split()).casefold()
        seen_bdd: set[tuple[str, str]] = set()
        for match in context.dictionaries.bdd_lore_matches(record.original):
            entry = match.entry
            if match.text.casefold() == orig_norm:
                continue
            if any(match.start < s_end and match.end > s_start for s_start, s_end in covered_spans):
                continue
            target_lemmas = [w.replace("ё", "е") for w in self._sequences(entry, entry.target, context)]
            target_surfaces = _surface_words(entry.target)
            if _contains_sequence(translation_lemmas, target_lemmas) or _contains_sequence(
                translation_surfaces, target_surfaces
            ):
                continue
            if len(target_surfaces) >= 2 and _contains_fuzzy_sequence(translation_surfaces, target_surfaces):
                continue
            if len(target_surfaces) == 1:
                stem = target_surfaces[0]
                if _matches_single_word_stem(translation_lemmas, stem) or _matches_single_word_stem(
                    translation_surfaces, stem
                ):
                    continue
            dedup_key = (entry.source.casefold(), entry.target.casefold())
            if dedup_key in seen_bdd:
                continue
            seen_bdd.add(dedup_key)
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="bdd_lore_term_mismatch",
                severity=Severity.INFO,
                category=IssueCategory.TERMINOLOGY,
                message=(
                    f"В оригинале есть лорный термин из базы 1С «{match.text}», "
                    f"но в переводе нет канонического варианта «{entry.target}»"
                ),
                original_fragment=match.text,
                suggestion=entry.target,
                confidence=0.55,
                source=entry.origin,
                evidence=[entry.origin],
                context={
                    "source_term": entry.source,
                    "approved": [entry.target],
                    "original_span": [match.start, match.end],
                },
            )
        if context.project_context:
            for conflict in context.project_context.conflicts:
                if re.search(rf"(?<![A-Za-zА-Яа-яЁё]){re.escape(conflict.source)}(?![A-Za-zА-Яа-яЁё])", record.original, re.IGNORECASE):
                    yield make_issue(
                        record,
                        analyzer=self.name,
                        rule_id="context_source_conflict",
                        severity=Severity.INFO,
                        category=IssueCategory.TERMINOLOGY,
                        message=(
                            f"{conflict.message}: «{conflict.value_a}» ({conflict.origin_a}) "
                            f"против «{conflict.value_b}» ({conflict.origin_b})"
                        ),
                        original_fragment=conflict.source,
                        confidence=0.4,
                        source="context-conflict",
                        evidence=[conflict.origin_a, conflict.origin_b],
                        context={
                            "source": conflict.source,
                            "value_a": conflict.value_a,
                            "origin_a": conflict.origin_a,
                            "priority_a": conflict.priority_a,
                            "value_b": conflict.value_b,
                            "origin_b": conflict.origin_b,
                            "priority_b": conflict.priority_b,
                        },
                    )

    def finalize(self, context: AnalyzerContext) -> Iterable[Issue]:
        return ()
