"""Checks translated Russian text for explicit obscenity."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import (
    Actionability,
    EetRecord,
    Issue,
    IssueCategory,
    ReviewStatus,
    Severity,
)

_TAG_RE = re.compile(r"<[^>]*>|\[\[[TPC]\d+\]\]", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SEPARATOR_RE = re.compile(r"(?<=\w)[^\w\s]+(?=\w)", re.UNICODE)
_CYRILLIC_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"бляд",
        r"блят",
        r"блдь",
        r"блть",
        r"бля(?=$)",
        r"пизд",
        r"пзд",
        r"пизец",
        r"пздец",
        r"пидарас",
        r"гандон|гондон",
        r"сук(?:а|и|е|у|ой|ою|ам|ами|ах)|суч(?:ка|ки|ке|ку|кой|ками|ках|ек)",
        r"хуй",
        r"ху[яеию]",
        r"хй",
        r"залуп",
        r"пидор",
        r"долбоеб",
        r"(?:^|(?:за|на|по|про|от|до|под|вы|у|об|раз|из|при|съ|объ|разъ|отъ|подъ|въ))"
        r"еб(?:а|у|и|л|н|ч|т|ло|лан|лк|ись)",
        r"(?:^|(?:за|на|по|про|от|до|под|вы|у|об|раз|из|при|съ|объ|разъ|отъ|подъ|въ))"
        r"ебе(?:т|шь|м|те|л)",
    )
)
_LATIN_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"pizd",
        r"blyad",
        r"blyat",
        r"(?:x|h)uy",
        r"yob",
        r"eb(?:at|al|is|uch|nut)",
        r"dolboyob",
        r"zalup",
        r"pidor",
    )
)
_VISUAL_TRANSLATION = str.maketrans(
    {
        "a": "а",
        "c": "с",
        "e": "е",
        "o": "о",
        "p": "р",
        "x": "х",
        "y": "у",
        "u": "у",
        "3": "з",
        "0": "о",
        "1": "и",
        "6": "б",
        "@": "а",
        "$": "с",
    }
)
_LATIN_MASK_TRANSLATION = str.maketrans({"0": "o", "1": "i", "3": "z", "6": "b", "@": "a", "$": "s"})


def _normalized_tokens(text: str) -> list[str]:
    visible = _TAG_RE.sub(" ", text or "")
    normalized = unicodedata.normalize("NFKC", visible).casefold().replace("ё", "е")
    normalized = "".join(
        char
        for char in normalized
        if unicodedata.category(char) not in {"Cf", "Mn", "Me"}
    )
    # Ignore punctuation inserted inside a word while preserving word boundaries.
    previous = None
    while previous != normalized:
        previous = normalized
        normalized = _SEPARATOR_RE.sub("", normalized)
    return [token.translate(_VISUAL_TRANSLATION) for token in _TOKEN_RE.findall(normalized)]


def contains_explicit_profanity(text: str) -> bool:
    """Return true for a bounded set of explicit Russian obscenity families.

    Generic insults and non-obscene substitutes are intentionally excluded.
    The source text must not be passed here. Markup and engine placeholders are
    removed before matching so their attributes do not cause false positives.
    """
    tokens = _normalized_tokens(text)
    if any(pattern.search(token) for token in tokens for pattern in _CYRILLIC_PATTERNS):
        return True

    # Common ASCII transliterations are checked separately from visual homoglyphs.
    raw = unicodedata.normalize("NFKC", _TAG_RE.sub(" ", text or "")).casefold()
    raw = "".join(char for char in raw if unicodedata.category(char) not in {"Cf", "Mn", "Me"})
    previous = None
    while previous != raw:
        previous = raw
        raw = _SEPARATOR_RE.sub("", raw)
    raw_tokens = [token.translate(_LATIN_MASK_TRANSLATION) for token in _TOKEN_RE.findall(raw)]
    if any(pattern.search(token) for token in raw_tokens for pattern in _LATIN_PATTERNS):
        return True

    # Catch forms split into single letters by spaces or punctuation, without
    # joining ordinary multi-letter words across phrase boundaries.
    run: list[str] = []
    for token in tokens + [""]:
        if len(token) == 1:
            run.append(token)
            continue
        if len(run) >= 3:
            compact = "".join(run)
            if any(pattern.search(compact) for pattern in _CYRILLIC_PATTERNS):
                return True
        run.clear()
    return False


class ProfanityAnalyzer(BaseAnalyzer):
    name = "profanity"
    thread_safe = True

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if not record.translation.strip() or not contains_explicit_profanity(record.translation):
            return ()
        issue = make_issue(
            record,
            analyzer=self.name,
            rule_id="explicit_profanity",
            severity=Severity.ERROR,
            category=IssueCategory.STYLE,
            message=(
                "Перевод содержит явную обсценную лексику. Замените её грубой, но не "
                "обсценной разговорной формой, сохранив эмоциональную силу реплики."
            ),
            confidence=1.0,
        )
        issue.review_status = ReviewStatus.CONFIRMED
        issue.actionability = Actionability.REPAIR_REQUIRED
        issue.blocking = True
        return (issue,)
