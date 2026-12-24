from __future__ import annotations

from mod_translation_qa.core.models import AutofixLevel, EetRecord, FixProposal, Issue

_LEVEL_ORDER = {
    AutofixLevel.SAFE: 0,
    AutofixLevel.REVIEW: 1,
    AutofixLevel.AI: 2,
}
_MODE_MAX = {
    "safe": AutofixLevel.SAFE,
    "review": AutofixLevel.REVIEW,
    "ai": AutofixLevel.AI,
    "all": AutofixLevel.AI,
}


class ProposalRejected(Exception):
    pass


def mode_max_level(mode: str) -> AutofixLevel:
    try:
        return _MODE_MAX[mode]
    except KeyError as exc:
        supported = ", ".join(_MODE_MAX)
        raise ValueError(f"unknown AutoFix mode {mode!r}; expected one of: {supported}") from exc


def eligible(issue: Issue, mode: str) -> bool:
    if not issue.suggestion or issue.fragment_start is None or issue.fragment_end is None:
        return False
    if issue.autofix_level == AutofixLevel.NONE:
        return False
    return _LEVEL_ORDER[issue.autofix_level] <= _LEVEL_ORDER[mode_max_level(mode)]


def build_proposal(issue: Issue, record: EetRecord) -> FixProposal:
    if issue.suggestion is None or issue.fragment_start is None or issue.fragment_end is None:
        raise ProposalRejected("issue has no concrete replacement")
    if issue.record_ordinal >= 0 and issue.record_ordinal != record.ordinal:
        raise ProposalRejected(f"record ordinal mismatch: {issue.record_ordinal} != {record.ordinal}")
    start, end = issue.fragment_start, issue.fragment_end
    if not (0 <= start <= end <= len(record.translation)):
        raise ProposalRejected("fragment span is outside the translation")
    if start == end:
        raise ProposalRejected("empty fragment span is ambiguous")
    before_fragment = record.translation[start:end]
    if before_fragment != issue.original_fragment:
        raise ProposalRejected(
            f"fragment changed: expected {issue.original_fragment!r}, got {before_fragment!r}"
        )
    after_text = record.translation[:start] + issue.suggestion + record.translation[end:]
    return FixProposal(
        issue_id=issue.issue_id,
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer=issue.analyzer,
        rule_id=issue.rule_id,
        level=issue.autofix_level,
        confidence=issue.confidence,
        fragment_start=start,
        fragment_end=end,
        before_fragment=before_fragment,
        after_fragment=issue.suggestion,
        before_text=record.translation,
        after_text=after_text,
    )


def resolve_conflicts(proposals: list[FixProposal]) -> tuple[list[FixProposal], int]:
    by_record: dict[int, list[FixProposal]] = {}
    for proposal in proposals:
        by_record.setdefault(proposal.record_ordinal, []).append(proposal)
    kept: list[FixProposal] = []
    conflicts = 0
    for _ordinal, items in by_record.items():
        items.sort(
            key=lambda p: (_LEVEL_ORDER[p.level], -p.confidence, p.fragment_start, p.fragment_end)
        )
        accepted: list[FixProposal] = []
        for proposal in items:
            overlap = any(
                proposal.fragment_start < other.fragment_end and other.fragment_start < proposal.fragment_end
                for other in accepted
            )
            if overlap:
                conflicts += 1
                continue
            accepted.append(proposal)
        kept.extend(accepted)
    return kept, conflicts
