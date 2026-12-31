"""Honest per-rule precision/recall evaluation helper (QA-LING-10).

Never estimates recall from positives alone; flags small samples and disputed labels explicitly.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any


def evaluate_rules(
    labeled_rows: list[dict[str, Any]],
    predictions: list[dict[str, Any]],
    *,
    small_sample_threshold: int = 20,
) -> dict[str, Any]:
    """Compute per-rule TP, FP, FN, precision, recall, sample_size, and small_sample flag."""
    truth_by_rule: dict[str, set[str]] = defaultdict(set)
    disputed_count = 0
    seen_ids: set[str] = set()
    for row in labeled_rows:
        rid = str(row.get("id") or "")
        seen_ids.add(rid)
        label = str(row.get("label") or "").strip().lower()
        if label == "disputed":
            disputed_count += 1
            continue
        if label in ("tp", "defect", "positive", "true"):
            rule = str(row.get("rule_id") or "")
            if rule:
                truth_by_rule[rule].add(rid)

    pred_by_rule: dict[str, set[str]] = defaultdict(set)
    for pred in predictions:
        rid = str(pred.get("id") or "")
        rule = str(pred.get("rule_id") or "")
        if rule and rid:
            pred_by_rule[rule].add(rid)

    all_rules = sorted(set(truth_by_rule.keys()) | set(pred_by_rule.keys()))
    per_rule: dict[str, dict[str, Any]] = {}
    for rule in all_rules:
        t_set = truth_by_rule.get(rule, set())
        p_set = pred_by_rule.get(rule, set())
        tp = len(t_set & p_set)
        fp = len(p_set - t_set)
        fn = len(t_set - p_set)
        prec = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
        rec = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
        sample_size = len(t_set | p_set)
        per_rule[rule] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": prec,
            "recall": rec,
            "sample_size": sample_size,
            "small_sample": sample_size < small_sample_threshold,
        }

    return {
        "total_labeled_rows": len(labeled_rows),
        "unique_ids": len(seen_ids),
        "disputed_rows": disputed_count,
        "rules": per_rule,
    }
