"""Unit tests for QA-TOK-01..QA-TOK-06 helpers."""
from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.core.qa_tok import (
    compact_evidence,
    group_homogeneous_defects,
    paginate_sequence,
    summarize_compact,
    summarize_qa_traffic,
    summarize_recheck_delta,
)


def test_qa_tok_01_compact_summary_respects_incomplete_coverage() -> None:
    incomplete = summarize_compact([], records_checked=0, coverage_complete=False)
    assert incomplete["clean"] is False
    clean = summarize_compact([], records_checked=10, coverage_complete=True)
    assert clean["clean"] is True


def test_qa_tok_02_pagination_no_gaps_or_dups() -> None:
    items = list(range(100))
    collected = []
    off = 0
    while True:
        page = paginate_sequence(items, offset=off, limit=30)
        collected.extend(page["items"])
        if not page["has_more"]:
            break
        off = page["next_offset"]
    assert collected == items


def test_qa_tok_03_compact_evidence() -> None:
    short = compact_evidence("Привет", "Прив", max_chars=50)
    assert short["truncated"] is False
    long_txt = "A" * 150 + "TARGET_FRAG" + "B" * 150
    ev = compact_evidence(long_txt, "TARGET_FRAG", max_chars=80)
    assert ev["truncated"] is True
    assert "TARGET_FRAG" in ev["snippet"]


def test_qa_tok_04_group_homogeneous_defects() -> None:
    issues = [{"analyzer": "game_rules", "rule_id": "yo_forbidden", "suggestion": "е", "record_id": f"r{i}"} for i in range(150)]
    groups = group_homogeneous_defects(issues)
    assert len(groups) == 1
    assert groups[0]["count"] == 150
    assert len(groups[0]["sample_ids"]) == 3


def test_qa_tok_05_06_delta_and_traffic() -> None:
    delta = summarize_recheck_delta({"a", "b"}, {"b", "c"}, rechecked_count=30, skipped_analyzers=["spelling"])
    assert delta["new"] == ["c"]
    assert delta["resolved"] == ["a"]
    assert delta["remaining"] == ["b"]
    t = summarize_qa_traffic([{"request_bytes": 100, "response_bytes": 400}, {"request_bytes": 50, "response_bytes": 200}])
    assert t["total_calls"] == 2
    assert t["total_response_bytes"] == 600
