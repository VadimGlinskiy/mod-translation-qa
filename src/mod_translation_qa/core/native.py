"""Optional Rust/PyO3 native accelerator shim with pure-Python fallback."""
from __future__ import annotations

import re

_TAG_RE = re.compile(r"<[^<>]+>")
_WS_RE = re.compile(r"\s+")
_WORD_SPLIT_RE = re.compile(r"[^\w']+")

try:
    from mod_translation_qa import _native_core as _nc

    NATIVE_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback when .pyd is not compiled
    _nc = None  # type: ignore[assignment]
    NATIVE_AVAILABLE = False


def fast_search_count(haystack: str, needle: str, case_sensitive: bool = True) -> int:
    if not needle:
        return 0
    if case_sensitive and _nc is not None:
        return int(_nc.fast_search_count(haystack, needle, True))
    if case_sensitive:
        return haystack.count(needle)
    # CPython's C str.lower().count() beats Rust's per-call UTF-8 to_lowercase() allocation.
    return haystack.lower().count(needle.lower())


def fast_search_count_lowered(haystack_lower: str, needle_lower: str) -> int:
    """Count matches against a pre-lowercased haystack without reallocating."""
    if not needle_lower:
        return 0
    if _nc is not None:
        return int(_nc.fast_search_count(haystack_lower, needle_lower, True))
    return haystack_lower.count(needle_lower)


def norm_whitespace(text: str) -> str:
    if _nc is not None:
        return str(_nc.norm_whitespace(text))
    return _WS_RE.sub(" ", text).strip()


def extract_html_tags(text: str) -> list[str]:
    if _nc is not None:
        return list(_nc.extract_html_tags(text))
    return _TAG_RE.findall(text)


def count_word_tokens(text: str) -> dict[str, int]:
    if _nc is not None:
        return dict(_nc.count_word_tokens(text))
    counts: dict[str, int] = {}
    for tok in _WORD_SPLIT_RE.split(text):
        if not tok:
            continue
        key = tok.lower()
        counts[key] = counts.get(key, 0) + 1
    return counts
