from __future__ import annotations

import re
from collections import Counter

TAG_RE = re.compile(r"<[^<>]+>")
_BUILTIN_PLACEHOLDER_PATTERNS = (
    r"\$\{[A-Za-z_][A-Za-z0-9_.-]*\}",
    r"\$[A-Za-z_][A-Za-z0-9_]*",
    r"\{\{\s*[A-Za-z_][A-Za-z0-9_.-]*\s*\}\}",
    r"@[A-Za-z_][A-Za-z0-9_]*@",
    r"%[A-Za-z][A-Za-z0-9_]*%",
    r"%(?:\d+\$)?[-+#0 ]*\d*(?:\.\d+)?(?:hh|ll|[hlLzjt])?[diuoxXfFeEgGaAcspn]",
    r"%[A-Za-z][A-Za-z0-9_]*",
    r"(?<!\{)\{(?:\d+|[A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}(?!\})",
    r"<Alias=[^<>]+>",
    r"(?<![A-Za-z0-9_])0x[0-9A-Fa-f]{4,}(?![A-Za-z0-9_])",
)
_GAME_IDENTIFIER_PATTERNS = (
    r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+(?![A-Za-z0-9_])",
    r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*\d[A-Za-z0-9_]*(?![A-Za-z0-9_])",
)


def normalized_tag(tag: str) -> str:
    inner = tag[1:-1].strip()
    if inner.startswith("/"):
        return f"</{inner[1:].strip().upper()}>"
    match = re.match(r"[A-Za-z0-9]+", inner)
    if not match:
        return tag
    name = match.group(0).upper()
    attrs = re.sub(r"\s+", " ", inner[match.end() :].strip()).replace("'", '"')
    return f"<{name}{(' ' + attrs) if attrs else ''}>"


def html_tag_names(text: str) -> list[str]:
    names: list[str] = []
    for tag in TAG_RE.findall(text or ""):
        match = re.match(r"<\s*/?\s*([A-Za-z][A-Za-z0-9]*)", tag)
        if match:
            names.append(match.group(1).upper())
    return names


def tag_counter(text: str) -> Counter[str]:
    return Counter(normalized_tag(tag) for tag in TAG_RE.findall(text or ""))


def placeholder_regex(
    patterns: list[str], *, include_game_identifiers: bool = True
) -> re.Pattern[str]:
    builtins = _BUILTIN_PLACEHOLDER_PATTERNS
    if include_game_identifiers:
        builtins += _GAME_IDENTIFIER_PATTERNS
    combined = tuple(dict.fromkeys((*patterns, *builtins)))
    return re.compile("|".join(f"(?:{pattern})" for pattern in combined))


def placeholder_tokens(
    text: str, patterns: list[str], *, include_game_identifiers: bool = True
) -> list[str]:
    regex = placeholder_regex(patterns, include_game_identifiers=include_game_identifiers)
    return [match.group(0) for match in regex.finditer(text or "")]
