from __future__ import annotations

import math
import re
from typing import Any

from pydantic import BaseModel, Field

from mod_translation_qa.core.models import Issue

LOCAL_CONTEXT_WINDOW = 4096
DEFAULT_RESPONSE_RESERVE = 768
DEFAULT_SAFETY_MARGIN = 192

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n{2,}")


def estimate_tokens(text: str) -> int:
    """Conservative token estimate (~3.2 chars/token for mixed EN/RU/JSON)."""
    if not text:
        return 0
    return math.ceil(len(text) / 3.2)


def collect_included_evidence(
    *,
    issues: list[Issue],
    approved_terms: list[dict[str, Any]],
    facts: list[dict[str, Any]],
) -> list[str]:
    """Single source of truth for evidence labels actually embedded in the AI prompt (Q13)."""
    labels: set[str] = {"ORIGINAL", "TRADUIT", "COMMENTAIRE"}
    for issue in issues:
        labels.add(f"{issue.analyzer}/{issue.rule_id}")
        labels.update(ref for ref in issue.evidence if ref)
    for term in approved_terms:
        origin = str(term.get("origin") or "").strip()
        if origin:
            labels.add(origin)
    for fact in facts:
        origin = str(fact.get("origin") or "").strip()
        if origin:
            labels.add(origin)
    return sorted(labels)


class TextChunk(BaseModel):
    start: int
    end: int
    text: str


def split_text_with_spans(text: str, max_chars: int) -> list[TextChunk]:
    """Split long text along sentence/paragraph boundaries preserving exact source spans (Q12)."""
    if not text:
        return []
    if len(text) <= max_chars:
        return [TextChunk(start=0, end=len(text), text=text)]

    chunks: list[TextChunk] = []
    pos = 0
    n = len(text)
    while pos < n:
        end = min(n, pos + max_chars)
        if end < n:
            # Prefer last sentence/paragraph boundary within window
            window = text[pos:end]
            last_break = None
            for m in _SENTENCE_SPLIT_RE.finditer(window):
                last_break = m.end()
            if last_break and last_break > max_chars // 4:
                end = pos + last_break
        chunks.append(TextChunk(start=pos, end=end, text=text[pos:end]))
        pos = end
    return chunks


class WindowPlan(BaseModel):
    fits: bool
    window_tokens: int = LOCAL_CONTEXT_WINDOW
    used_tokens: int
    response_reserve: int
    safety_margin: int
    included_distant_context: list[str] = Field(default_factory=list)
    dropped_distant_context: list[str] = Field(default_factory=list)
    unchecked_fragment: bool = False
    reason: str = ""


def plan_token_window(
    *,
    instructions: str,
    schema_text: str,
    original: str,
    translation: str,
    evidence_items: list[str],
    distant_context: list[str] | None = None,
    window_tokens: int = LOCAL_CONTEXT_WINDOW,
    response_reserve: int = DEFAULT_RESPONSE_RESERVE,
    safety_margin: int = DEFAULT_SAFETY_MARGIN,
) -> WindowPlan:
    """Fit prompt inside local 4096-token window, dropping distant context first (Q12)."""
    budget = window_tokens - response_reserve - safety_margin
    mandatory = (
        estimate_tokens(instructions)
        + estimate_tokens(schema_text)
        + estimate_tokens(original)
        + estimate_tokens(translation)
        + sum(estimate_tokens(e) for e in evidence_items)
    )
    if mandatory > budget:
        return WindowPlan(
            fits=False,
            window_tokens=window_tokens,
            used_tokens=mandatory,
            response_reserve=response_reserve,
            safety_margin=safety_margin,
            dropped_distant_context=list(distant_context or []),
            unchecked_fragment=True,
            reason="Обязательный контекст (инструкции/схема/текст/доказательства) превышает окно 4096 токенов",
        )

    included: list[str] = []
    dropped: list[str] = []
    used = mandatory
    for item in distant_context or []:
        cost = estimate_tokens(item)
        if used + cost <= budget:
            included.append(item)
            used += cost
        else:
            dropped.append(item)

    return WindowPlan(
        fits=True,
        window_tokens=window_tokens,
        used_tokens=used,
        response_reserve=response_reserve,
        safety_margin=safety_margin,
        included_distant_context=included,
        dropped_distant_context=dropped,
        unchecked_fragment=False,
    )


def select_issues_for_ai(
    issues: list[Issue],
    *,
    issue_ids: set[str] | None = None,
    analyzers: set[str] | None = None,
    rule_ids: set[str] | None = None,
) -> list[Issue]:
    """Select an explicit subset of local QA issues for optional AI review (Q11)."""
    selected: list[Issue] = []
    for issue in issues:
        if issue_ids is not None and issue.issue_id not in issue_ids:
            continue
        if analyzers is not None and issue.analyzer not in analyzers:
            continue
        if rule_ids is not None and issue.rule_id not in rule_ids:
            continue
        selected.append(issue)
    return selected


class AiUsageRecord(BaseModel):
    """Separate AI accounting without conflating with translation cost (Q14)."""

    executor: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    actual_cost_usd: float | None = None
    allow_hidden_handoff: bool = False


class MixedModeHandoffPlan(BaseModel):
    """Explicit opt-in handoff plan for complex items (Q16). Disabled by default."""

    enabled: bool = False
    target_executor: str
    record_ids: list[str]
    estimated_cost_usd: float | None = None
    accepted: bool = False

    def resolve(self) -> tuple[list[str], list[str]]:
        """Return (forwarded_record_ids, manual_review_record_ids)."""
        if not self.enabled or not self.accepted:
            return [], list(self.record_ids)
        return list(self.record_ids), []
