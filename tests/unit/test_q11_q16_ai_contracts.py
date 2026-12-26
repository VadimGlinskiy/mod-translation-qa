from __future__ import annotations

import json

import pytest

from mod_translation_qa.ai.budget import (
    AiUsageRecord,
    MixedModeHandoffPlan,
    collect_included_evidence,
    plan_token_window,
    select_issues_for_ai,
    split_text_with_spans,
)
from mod_translation_qa.ai.prompts import build_review_request
from mod_translation_qa.ai.reviewer import AiReviewer
from mod_translation_qa.context.models import ContextFile, PlotFact, ProjectContext
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordIdentity, Severity
from mod_translation_qa.profiles.loader import load_profile


class _StaticProvider:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


def _record(orig: str = "Hello world.", trad: str = "Привет, мир.") -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup="INFO", form_id="01000001", edid="D1", champ="NAM1", index="0"),
        original=orig,
        translation=trad,
        status="50",
        comment="speaker=Diana",
        idstexte="",
        icon="",
        perso="",
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
    )


def _issue(issue_id: str, analyzer: str, rule_id: str, evidence: list[str] | None = None) -> Issue:
    return Issue(
        issue_id=issue_id,
        record_id="INFO:01000001:D1:NAM1:0",
        analyzer=analyzer,
        rule_id=rule_id,
        severity=Severity.WARNING,
        category=IssueCategory.SEMANTIC,
        message="msg",
        original_text="Hello world.",
        translated_text="Привет, мир.",
        evidence=evidence or [],
    )


def test_q11_explicit_issue_selection() -> None:
    issues = [
        _issue("i1", "semantic", "negation_lost"),
        _issue("i2", "technical", "placeholder_mismatch"),
        _issue("i3", "grammar", "lt_spelling"),
    ]
    assert [i.issue_id for i in select_issues_for_ai(issues, issue_ids={"i1"})] == ["i1"]
    assert [i.issue_id for i in select_issues_for_ai(issues, analyzers={"semantic"})] == ["i1"]
    assert [i.issue_id for i in select_issues_for_ai(issues, rule_ids={"placeholder_mismatch"})] == ["i2"]


def test_q12_4096_token_window_drops_distant_context_first_and_splits_long_text() -> None:
    # Fits when distant context is trimmed
    distant = ["distant_note " * 400, "second_distant " * 400]
    plan = plan_token_window(
        instructions="Review translation.",
        schema_text='{"verdict":"ok"}',
        original="Hello.",
        translation="Привет.",
        evidence_items=["ORIGINAL", "TRADUIT"],
        distant_context=distant,
        window_tokens=4096,
    )
    assert plan.fits is True
    assert plan.unchecked_fragment is False
    assert len(plan.dropped_distant_context) >= 1

    # Overflow of mandatory context explicitly flags unchecked_fragment
    overflow = plan_token_window(
        instructions="Review translation.",
        schema_text='{"verdict":"ok"}',
        original="x" * 15000,
        translation="y" * 15000,
        evidence_items=[],
        window_tokens=4096,
    )
    assert overflow.fits is False
    assert overflow.unchecked_fragment is True

    # Sentence-boundary splitting preserves exact source spans
    text = "First sentence. Second sentence. Third sentence."
    chunks = split_text_with_spans(text, max_chars=25)
    assert len(chunks) >= 2
    assert "".join(c.text for c in chunks) == text
    for c in chunks:
        assert text[c.start : c.end] == c.text


def test_q13_shared_evidence_rejects_hidden_or_dropped_sources() -> None:
    rec = _record()
    profile = load_profile("oblivion")
    # Hidden/dropped fact for a DIFFERENT speaker must NOT be accepted in evidence
    ctx = ProjectContext(
        files=[
            ContextFile(
                path="hidden.md",
                kind="plot",
                file_name="hidden.md",
                size_bytes=10,
                modified_at="2026-01-01T00:00:00Z",
                sha256="a" * 64,
            )
        ],
        plot_facts=[PlotFact(subject="OtherNPC", fact="Secret", origin="hidden_fact.md")],
    )
    _, user_prompt = build_review_request(rec, [], profile, ctx)
    payload = json.loads(user_prompt)
    assert "hidden_fact.md" not in payload["allowed_evidence_labels"]
    assert "hidden.md" not in payload["allowed_evidence_labels"]

    reviewer = AiReviewer(
        _StaticProvider(
            {
                "record_id": rec.record_id,
                "verdict": "suspect",
                "confidence": 0.7,
                "summary": "Check",
                "issues": [
                    {
                        "rule_id": "lore_check",
                        "severity": "warning",
                        "fragment": "Привет",
                        "suggestion": None,
                        "explanation": "Cites dropped source",
                        "evidence": ["hidden_fact.md"],
                        "confidence": 0.7,
                    }
                ],
            }
        )
    )
    with pytest.raises(ValueError, match="unknown evidence labels"):
        reviewer.review(rec, [], profile, ctx)


def test_q14_q16_usage_accounting_no_hidden_handoff_and_opt_in_mixed_mode() -> None:
    usage = AiUsageRecord(executor="local", model="qwen-4b")
    assert usage.actual_cost_usd is None
    assert usage.allow_hidden_handoff is False

    # Mixed mode disabled by default -> all records stay for manual review
    plan_default = MixedModeHandoffPlan(
        target_executor="cloud",
        record_ids=["r1", "r2"],
        estimated_cost_usd=0.05,
    )
    assert plan_default.resolve() == ([], ["r1", "r2"])

    # Enabled but declined by user -> manual review
    plan_declined = plan_default.model_copy(update={"enabled": True, "accepted": False})
    assert plan_declined.resolve() == ([], ["r1", "r2"])

    # Explicitly enabled AND accepted -> forwarded
    plan_accepted = plan_default.model_copy(update={"enabled": True, "accepted": True})
    assert plan_accepted.resolve() == (["r1", "r2"], [])
