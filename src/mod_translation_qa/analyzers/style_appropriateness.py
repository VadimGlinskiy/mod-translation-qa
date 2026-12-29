"""Era-aware style appropriateness, anachronisms, slang, and calques (Stage E / QA-E01..E12).

All signals are strictly non-blocking editorial hints (INFO, review_only, no AutoFix).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from mod_translation_qa.core.models import RecordKind
from mod_translation_qa.dictionaries.style_catalog import (
    SettingMode,
    StyleCatalog,
    StyleCatalogEntry,
    load_style_catalog,
)
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders

OriginAssessment = Literal["image_present", "possibly_introduced", "unclear"]

ERA_BY_PROFILE: dict[str, str] = {
    "morrowind": "fantasy",
    "oblivion": "fantasy",
    "skyrim": "fantasy",
    "fallout3": "retro_scifi",
    "vegas": "retro_scifi",
    "fallout4": "retro_scifi",
}


@dataclass(frozen=True, slots=True)
class StyleHit:
    pattern_id: str
    rule_id: str
    message: str
    fragment: str
    start: int
    end: int
    source: str
    origin_assessment: OriginAssessment = "possibly_introduced"
    alternatives: tuple[str, ...] = ()


_CATEGORY_TO_RULE_ID: dict[str, str] = {
    "anachronism": "anachronism_hint",
    "modern_slang": "modern_slang_hint",
    "modern_idiom": "modern_slang_hint",
    "bureaucratic": "contextual_register_hint",
    "calque": "calque_hint",
}


@lru_cache(maxsize=1)
def _default_catalog() -> StyleCatalog:
    return load_style_catalog()


def assess_original_image(entry: StyleCatalogEntry, original: str) -> OriginAssessment:
    """Compare a style hit against record.original using entry.english_cues (QA-E04)."""
    if not original or not original.strip():
        return "unclear"
    if not entry.english_cues:
        return "possibly_introduced"
    low = original.casefold()
    for cue in entry.english_cues:
        if re.search(rf"(?<![a-z0-9]){re.escape(cue.casefold())}(?![a-z0-9])", low):
            return "image_present"
    return "possibly_introduced"


def _lemma_span_matches(
    masked: str,
    required_lemmas: list[str],
    morph: Any,
) -> list[tuple[int, int]]:
    """Find all tight spans inside sentences containing required lemmas in order (QA-E03)."""
    if morph is None or not required_lemmas:
        return []
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[А-ЯЁа-яё]+", masked)]
    if len(words) < len(required_lemmas):
        return []
    req_cf = [lem.casefold().replace("ё", "е") for lem in required_lemmas]
    word_lemmas: list[set[str]] = []
    for text, _s, _e in words:
        forms = {text.casefold().replace("ё", "е")}
        try:
            for info in morph.parse(text):
                if info.normal_form:
                    forms.add(info.normal_form.casefold().replace("ё", "е"))
        except Exception:
            pass
        word_lemmas.append(forms)

    found: list[tuple[int, int]] = []
    req_idx = 0
    start_pos: int | None = None
    for idx, forms in enumerate(word_lemmas):
        if req_cf[req_idx] in forms:
            if req_idx == 0:
                start_pos = words[idx][1]
            req_idx += 1
            if req_idx == len(req_cf):
                end_pos = words[idx][2]
                assert start_pos is not None
                if not re.search(r"[.!?;\n\r]", masked[start_pos:end_pos]):
                    found.append((start_pos, end_pos))
                req_idx = 0
                start_pos = None
    return found


def _dedupe_overlapping(hits: list[StyleHit]) -> list[StyleHit]:
    """Keep the most specific (longest) hit when multiple spans overlap (QA-E03)."""
    ordered = sorted(hits, key=lambda h: (-(h.end - h.start), h.start, h.pattern_id))
    kept: list[StyleHit] = []
    for hit in ordered:
        if any(hit.start < k.end and k.start < hit.end for k in kept):
            continue
        kept.append(hit)
    kept.sort(key=lambda h: (h.start, h.pattern_id))
    return kept


def check_style_appropriateness(
    *,
    profile_id: str,
    kind: RecordKind,
    original: str,
    translation: str,
    setting_mode: SettingMode = SettingMode.NORMAL,
    catalog: StyleCatalog | None = None,
    morph: Any = None,
    placeholder_patterns: list[str] | None = None,
    decision_store: Any = None,
    mod_scope: str = "",
    record_uid: str = "",
    profile_version: str = "",
    context_sig: str = "",
) -> list[StyleHit]:
    """Return non-blocking editorial hits for anachronisms, slang, calques, and register."""
    active_catalog = catalog if catalog is not None else _default_catalog()
    masked = mask_tags_and_placeholders(translation, placeholder_patterns)
    kind_str = kind.value if isinstance(kind, RecordKind) else str(kind)
    hits: list[StyleHit] = []

    for entry in active_catalog.entries:
        if not active_catalog.applies_to(
            entry,
            game=profile_id,
            record_kind=kind_str,
            setting_mode=setting_mode,
        ):
            continue

        assessment = assess_original_image(entry, original)
        # For calques, matching english_cues confirms the literal translation rather than excusing it.
        if entry.category != "calque" and assessment == "image_present":
            continue

        rule_id = _CATEGORY_TO_RULE_ID.get(entry.category, "contextual_register_hint")
        spans: list[tuple[int, int]] = []
        for match in re.finditer(entry.pattern, masked, flags=re.IGNORECASE):
            spans.append((match.start(), match.end()))
        if not spans and morph is not None and len(entry.required_lemmas) >= 2:
            spans.extend(_lemma_span_matches(masked, entry.required_lemmas, morph))

        for start, end in spans:
            fragment = translation[start:end]
            if decision_store is not None and mod_scope:
                decision = decision_store.lookup_scoped(
                    mod_scope=mod_scope,
                    record_uid=record_uid,
                    rule_id=rule_id,
                    rule_version=entry.version,
                    translation_text=translation,
                    original_text=original,
                    context_sig=context_sig,
                    profile_version=profile_version,
                    fragment=fragment,
                    game=profile_id,
                )
                if decision is not None and decision.verdict in {"false_positive", "acceptable_variant"}:
                    continue
            hits.append(
                StyleHit(
                    pattern_id=entry.id,
                    rule_id=rule_id,
                    message=f"{entry.explanation}: «{fragment}»",
                    fragment=fragment,
                    start=start,
                    end=end,
                    source=entry.source,
                    origin_assessment=assessment,
                    alternatives=tuple(entry.alternatives),
                )
            )
    return _dedupe_overlapping(hits)
