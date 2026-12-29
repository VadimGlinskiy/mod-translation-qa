from __future__ import annotations

import re
from collections import Counter

TAG_RE = re.compile(r"<[^<>]+>")
_BUILTIN_PLACEHOLDER_PATTERNS = (
    r"\$\{[A-Za-z_][A-Za-z0-9_.-]*\}",
    r"\$[A-Za-z_][A-Za-z0-9_]*",
    r"\{\{\s*[A-Za-z_][A-Za-z0-9_.-]*\s*\}\}",
    r"@[A-Za-z_][A-Za-z0-9_]*@",
    r"%%",
    r"%[A-Za-z][A-Za-z0-9_]*%",
    r"%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?(?:hh|ll|[hlLzjt])?[diuoxXfFeEgGaAcspn]",
    r"%[A-Za-z][A-Za-z0-9_]*",
    r"(?<!\{)\{(?:\d+|[A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}(?!\})",
    r"<Alias=[^<>]+>",
    r"(?<![A-Za-z0-9_])0x[0-9A-Fa-f]{4,}(?![A-Za-z0-9_])",
)
_POSITIONAL_PRINTF_RE = re.compile(
    r"%%|%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?(?:hh|ll|[hlLzjt])?[diuoxXfFeEgGaAcspn]"
)
_RESIDUAL_MARKER_RE = re.compile(
    r"(?:\[\[|\{\{|<<|\[@|\[#)[TP]\d+(?:\]\]|\}\}|>>|@\]|#\])"
    r"|\[\[M\d+:[TP]\d+:M\d+\]\]"
)
_VOID_HTML_TAGS = frozenset({"BR", "IMG", "HR", "META", "LINK", "INPUT"})
_SMART_QUOTE_MAP = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "'": '"'})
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
    attrs = re.sub(r"\s+", " ", inner[match.end() :].strip()).translate(_SMART_QUOTE_MAP)
    attrs = re.sub(r"\s*=\s*", "=", attrs)
    return f"<{name}{(' ' + attrs) if attrs else ''}>"


def positional_printf_tokens(text: str) -> list[str]:
    """Return ordered positional printf specifiers (excluding %% and indexed %1$s)."""
    out: list[str] = []
    for m in _POSITIONAL_PRINTF_RE.finditer(text or ""):
        tok = m.group(0)
        if tok == "%%" or "$" in tok:
            continue
        out.append(tok)
    return out


def check_tag_nesting(text: str) -> list[str]:
    """Detect cross-closed or unmatched closing HTML tags while allowing void tags (<BR>, <IMG>)."""
    errors: list[str] = []
    stack: list[str] = []
    for raw in TAG_RE.findall(text or ""):
        inner = raw[1:-1].strip()
        if not inner or inner.endswith("/"):
            continue
        if inner.startswith("/"):
            name = re.sub(r"\s+", "", inner[1:]).upper()
            if not name or name in _VOID_HTML_TAGS:
                continue
            if not stack:
                errors.append(f"unmatched_closing_tag:{name}")
            elif stack[-1] == name:
                stack.pop()
            elif name in stack:
                errors.append(f"cross_closed_tag:{stack[-1]}/{name}")
                idx = len(stack) - 1 - stack[::-1].index(name)
                del stack[idx]
            else:
                errors.append(f"unmatched_closing_tag:{name}")
        else:
            m = re.match(r"([A-Za-z][A-Za-z0-9]*)", inner)
            if not m:
                continue
            name = m.group(1).upper()
            if name in _VOID_HTML_TAGS or "=" in name or inner.upper().startswith("ALIAS="):
                continue
            stack.append(name)
    return errors


def find_residual_markers(original: str, translated: str) -> list[str]:
    """Return residual transport markers introduced in translated that were not literal in original."""
    orig_counts = Counter(_RESIDUAL_MARKER_RE.findall(original or ""))
    trad_counts = Counter(_RESIDUAL_MARKER_RE.findall(translated or ""))
    extra = trad_counts - orig_counts
    return sorted(extra.elements())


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
