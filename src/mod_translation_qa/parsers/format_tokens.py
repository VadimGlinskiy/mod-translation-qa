from __future__ import annotations

import re
from collections import Counter

TAG_RE = re.compile(r"<[^<>]+>")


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


def tag_counter(text: str) -> Counter[str]:
    return Counter(normalized_tag(tag) for tag in TAG_RE.findall(text or ""))


def placeholder_regex(patterns: list[str]):
    if not patterns:
        return None
    return re.compile("|".join(f"(?:{p})" for p in patterns))


def placeholder_tokens(text: str, patterns: list[str]) -> list[str]:
    regex = placeholder_regex(patterns)
    if regex is None:
        return []
    return [m.group(0) for m in regex.finditer(text or "")]
