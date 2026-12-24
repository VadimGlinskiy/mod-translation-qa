from __future__ import annotations

import re
from dataclasses import dataclass

from mod_translation_qa.parsers.format_tokens import placeholder_regex

WHITESPACE_RE = re.compile(r"\s+")
HTML_TAG_RE = re.compile(r"<[^<>]+>")
PLACEHOLDER_RE = placeholder_regex([])
BRACKET_TOKEN_RE = re.compile(r"\[(?:PAGEBREAK|[A-Z][A-Z0-9_]*)\]", re.IGNORECASE)
CYRILLIC_TOKEN_RE = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*")
WORD_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:['’\-][A-Za-zА-Яа-яЁё]+)*")
SENTENCE_BOUNDARY_RE = re.compile(r"[.!?…\n]+")


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    start: int
    end: int


def norm_text(value: str) -> str:
    return WHITESPACE_RE.sub(" ", (value or "").strip())


def mask_ranges(text: str, ranges: list[tuple[int, int]]) -> str:
    if not ranges:
        return text
    chars = list(text)
    for start, end in ranges:
        for i in range(max(0, start), min(len(chars), end)):
            if chars[i] not in "\r\n":
                chars[i] = " "
    return "".join(chars)


def mask_tags_and_placeholders(
    text: str,
    placeholder_patterns: list[str] | None = None,
    *,
    include_game_identifiers: bool = True,
) -> str:
    ranges = [(m.start(), m.end()) for m in HTML_TAG_RE.finditer(text)]
    placeholders = placeholder_regex(
        placeholder_patterns or [], include_game_identifiers=include_game_identifiers
    )
    ranges += [(m.start(), m.end()) for m in placeholders.finditer(text)]
    ranges += [(m.start(), m.end()) for m in BRACKET_TOKEN_RE.finditer(text)]
    return mask_ranges(text, ranges)


def protected_ranges(
    text: str,
    placeholder_patterns: list[str] | None = None,
    *,
    include_game_identifiers: bool = True,
) -> list[tuple[int, int]]:
    ranges = [(m.start(), m.end()) for m in HTML_TAG_RE.finditer(text)]
    placeholders = placeholder_regex(
        placeholder_patterns or [], include_game_identifiers=include_game_identifiers
    )
    ranges += [(m.start(), m.end()) for m in placeholders.finditer(text)]
    ranges += [(m.start(), m.end()) for m in BRACKET_TOKEN_RE.finditer(text)]
    return sorted(ranges)


def in_ranges(position: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in ranges)



def split_sentence_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for match in SENTENCE_BOUNDARY_RE.finditer(text):
        end = match.start()
        if text[start:end].strip():
            spans.append((start, end))
        start = match.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


def tokenize_cyrillic(text: str) -> list[Token]:
    return [Token(m.group(0), m.start(), m.end()) for m in CYRILLIC_TOKEN_RE.finditer(text)]


def tokenize_words(text: str) -> list[Token]:
    return [Token(m.group(0), m.start(), m.end()) for m in WORD_TOKEN_RE.finditer(text)]


def has_cyrillic(text: str) -> bool:
    return bool(re.search(r"[А-Яа-яЁё]", text or ""))


def restore_case(original: str, replacement: str) -> str:
    """pymorphy3 returns lowercase forms; keep the source token's casing."""
    if not replacement:
        return replacement
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    if original[:1].islower():
        return replacement[:1].lower() + replacement[1:]
    return replacement
