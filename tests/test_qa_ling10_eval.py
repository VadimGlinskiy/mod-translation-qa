"""Tests for QA-LING-10 per-rule evaluation helper."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.core.rule_eval import evaluate_rules


def test_evaluate_rules_metrics_and_flags() -> None:
    labeled = [
        {"id": "1", "rule_id": "spatial_north_south", "label": "tp"},
        {"id": "2", "rule_id": "spatial_north_south", "label": "tp"},
        {"id": "3", "rule_id": "spatial_north_south", "label": "disputed"},
        {"id": "4", "rule_id": "clean", "label": "fp"},
    ]
    preds = [
        {"id": "1", "rule_id": "spatial_north_south"},
        {"id": "4", "rule_id": "spatial_north_south"},
    ]
    res = evaluate_rules(labeled, preds)
    assert res["disputed_rows"] == 1
    r = res["rules"]["spatial_north_south"]
    assert (r["tp"], r["fp"], r["fn"]) == (1, 1, 1)
    assert r["precision"] == 0.5
    assert r["recall"] == 0.5
    assert r["small_sample"] is True


def test_sanitized_stage10_3_labels_present() -> None:
    p = Path(__file__).resolve().parent / "regression" / "stage10_3_labels_sanitized.json"
    assert p.is_file()
    data = json.loads(p.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data.get("rows", data.get("items", []))
    assert len(rows) > 0
