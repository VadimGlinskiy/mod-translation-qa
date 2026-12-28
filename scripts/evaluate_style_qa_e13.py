"""Evaluate QA-E13 frozen golden dataset with Wilson 95% CI (automated regression check)."""
from __future__ import annotations

import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path

from mod_translation_qa.analyzers.style_appropriateness import check_style_appropriateness
from mod_translation_qa.core.models import RecordKind
from mod_translation_qa.dictionaries.style_catalog import SettingMode


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + (z * z) / (4 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def main() -> None:
    golden_path = Path("tests/regression/style_review_stage1_golden.json")
    data = json.loads(golden_path.read_text(encoding="utf-8"))
    cases = data["cases"]

    totals: Counter[str] = Counter()
    by_family: dict[str, Counter[str]] = defaultdict(Counter)
    by_game: dict[str, Counter[str]] = defaultdict(Counter)
    flagged_total = 0

    t0 = time.perf_counter()
    for case in cases:
        hits = check_style_appropriateness(
            profile_id=case["game"],
            kind=RecordKind(case["record_kind"]),
            original=case["original"],
            translation=case["translation"],
            setting_mode=SettingMode(case.get("setting_mode", "normal")),
        )
        predicted = bool(hits)
        if predicted:
            flagged_total += 1
        expected = case["expected"]
        family = case.get("family", "unknown")
        if expected == "insufficient_context":
            outcome = "unclear_flagged" if predicted else "unclear_clean"
        elif expected == "inappropriate":
            outcome = "TP" if predicted else "FN"
        else:
            outcome = "FP" if predicted else "TN"
        totals[outcome] += 1
        by_family[family][outcome] += 1
        by_game[case["game"]][outcome] += 1
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    tp, fp, fn, tn = totals["TP"], totals["FP"], totals["FN"], totals["TN"]
    report = {
        "task": "QA-E13",
        "reviewer_type": "automated_regression_check",
        "total_cases": len(cases),
        "elapsed_ms_per_1000": round((elapsed_ms / max(1, len(cases))) * 1000.0, 2),
        "signals_per_1000": round((flagged_total / max(1, len(cases))) * 1000.0, 1),
        "totals": dict(totals),
        "precision_ci95": wilson_ci(tp, tp + fp),
        "recall_ci95": wilson_ci(tp, tp + fn),
        "fpr_ci95": wilson_ci(fp, fp + tn),
        "by_family": {k: dict(v) for k, v in sorted(by_family.items())},
        "by_game": {k: dict(v) for k, v in sorted(by_game.items())},
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
