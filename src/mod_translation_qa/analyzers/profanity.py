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
_EB_PREFIX = (
    r"(?:за|на|по|про|от|до|под|вы|у|об|раз|из|при|недо|пере|"
    r"съ|объ|разъ|отъ|подъ|въ|сь|обь|разь|оть|подь|вь)?"
)
_HUY_PREFIX = r"(?:о|по|на|за|про|до|с|в|у|об|от|раз|не|ни|при|под)?"
_CYRILLIC_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"^(?:вы|про)?бляд",
        r"^блят",
        r"^блдь",
        r"^блть",
        r"^бля$",
        r"пизд",
        r"пзд",
        r"пизец",
        r"пздец",
        r"пидарас",
        r"гандон|гондон",
        r"^сук(?:а|и|е|у|ой|ою|ам|ами|ах)$",
        r"^суч(?:ка|ки|ке|ку|кой|ками|ках|ек|ий|ья|ью|ьей|ьего|ьему|ьим|ьих|ье|ьи)$",
        rf"^{_HUY_PREFIX}хуй",
        rf"^{_HUY_PREFIX}ху[яеию]",
        r"хй",
        r"залуп",
        r"пидор",
        r"долбоеб",
        rf"^{_EB_PREFIX}еб(?:$|а|у|и|ы|л|н|о|ч|т|ь|ень|ен|ись)",
        rf"^{_EB_PREFIX}ебе(?:т|шь|м|те|л|нь)",
    )
)
_LATIN_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"pizd",
        r"^blyad",
        r"^blyat",
        r"(?:x|h)uy",
        r"^(?:na|po|o|za|do|ni|s)?(?:x|h)ui(?:n|lo|nya|$)",
        r"yob",
        r"^(?:za|na|po|pro|ot|do|pod|vy|u|ob|raz|iz|pri|nedo|pere)?eb(?:at|al|is|uch|nut|lan|an(?:at|y|o))",
        r"dolboyob",
        r"zalup",
        r"pidor",
        r"gandon|gondon",
        r"^suka$",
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
    raw_run: list[str] = []
    for token in raw_tokens + [""]:
        if len(token) == 1:
            raw_run.append(token)
            continue
        if len(raw_run) >= 3:
            compact = "".join(raw_run)
            if any(pattern.search(compact) for pattern in _LATIN_PATTERNS):
                return True
        raw_run.clear()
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
