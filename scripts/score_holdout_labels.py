"""Score completed QA-A11 human holdout labels with Wilson 95% CI and agreement (no fake labels)."""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

VALID = {"TP", "FP", "FN", "TN", "unclear"}


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + (z * z) / (4 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def main() -> None:
    csv_path = Path(sys.argv[1] if len(sys.argv) > 1 else "qa_workspace/qa_a11_holdout_kit/holdout_6games_sample.csv")
    if not csv_path.is_file():
        print(f"File not found: {csv_path}")
        raise SystemExit(2)

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    labeled_r1 = 0
    labeled_r2 = 0
    both_labeled = 0
    agree = 0
    by_game: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)

    for row in rows:
        l1 = (row.get("reviewer_1_label") or "").strip()
        l2 = (row.get("reviewer_2_label") or "").strip()
        if l1 in VALID:
            labeled_r1 += 1
        if l2 in VALID:
            labeled_r2 += 1
        if l1 in VALID and l2 in VALID:
            both_labeled += 1
            if l1 == l2:
                agree += 1
                by_game[row["game"]][l1] += 1
                if row.get("rule"):
                    by_rule[row["rule"]][l1] += 1
            else:
                by_game[row["game"]]["disagree"] += 1
                if row.get("rule"):
                    by_rule[row["rule"]]["disagree"] += 1

    summary: dict[str, object] = {
        "file": str(csv_path),
        "total_rows": len(rows),
        "labeled_reviewer_1": labeled_r1,
        "labeled_reviewer_2": labeled_r2,
        "both_labeled": both_labeled,
        "agreement_rate": round(agree / both_labeled, 4) if both_labeled else None,
        "status": "pending_human_labels" if both_labeled == 0 else "scored",
        "by_game": {},
        "by_rule": {},
    }
    for key, cnt in sorted(by_game.items()):
        tp, fp, fn, tn = cnt["TP"], cnt["FP"], cnt["FN"], cnt["TN"]
        summary["by_game"][key] = {  # type: ignore[index]
            "counts": dict(cnt),
            "precision_ci95": wilson_ci(tp, tp + fp),
            "recall_ci95": wilson_ci(tp, tp + fn),
            "fpr_ci95": wilson_ci(fp, fp + tn),
        }
    for key, cnt in sorted(by_rule.items()):
        tp, fp = cnt["TP"], cnt["FP"]
        summary["by_rule"][key] = {  # type: ignore[index]
            "counts": dict(cnt),
            "precision_ci95": wilson_ci(tp, tp + fp),
        }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
