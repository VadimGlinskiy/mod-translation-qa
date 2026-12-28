"""Honest AI first-pass review of the QA-A11 412-row holdout sample.

Explicitly labels every result as `ai_single_reviewer_draft` (never fills `reviewer_2_label`).
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

SRC_CSV = Path("qa_workspace/qa_a11_holdout_kit/holdout_6games_sample.csv")
OUT_CSV = Path("qa_workspace/qa_a11_holdout_kit/holdout_6games_ai_reviewed.csv")
OUT_JSON = Path("qa_workspace/qa_a11_holdout_kit/ai_first_pass_report.json")

_PRINTF_RE = re.compile(r"%(?:[0-9.]*[A-Za-z]|[A-Za-z][A-Za-z0-9_]*%?)")
_BRACE_RE = re.compile(r"\{[A-Za-z0-9_А-Яа-яЁё]+\}")
_SPACE_PUNCT_RE = re.compile(r"[ \t]+[!?]")
_DIGITS_RE = re.compile(r"\d+")
_RU_NUM_WORDS = {
    "ноль", "один", "одна", "одно", "два", "две", "три", "четыре", "пять",
    "шесть", "семь", "восемь", "девять", "десять", "двадцать", "тридцать",
    "сорок", "пятьдесят", "сто", "тысяча", "тысяч", "двух", "трёх", "трех",
    "пяти", "десяти", "сотни", "первый", "второй", "третий",
}
_RU_VY_RE = re.compile(r"\b(?:вы|вас|вам|вами|ваш|ваша|ваше|вашего|вашей|ваши)\b", re.IGNORECASE)
_CYR_RE = re.compile(r"[А-Яа-яЁё]")
_LAT_RE = re.compile(r"[A-Za-z]{2,}")


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + (z * z) / (4 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def review_row(row: dict[str, str]) -> tuple[str, str]:
    bucket = row["bucket"]
    rule = row["rule"]
    orig = row["original"] or ""
    trans = row["translation"] or ""
    frag = row["fragment"] or ""

    if bucket == "unflagged":
        orig_ph = Counter(_PRINTF_RE.findall(orig))
        trans_ph = Counter(_PRINTF_RE.findall(trans))
        if orig_ph != trans_ph:
            return "FN", "ai_single_reviewer_draft: printf placeholder mismatch"
        if _SPACE_PUNCT_RE.search(trans):
            return "FN", "ai_single_reviewer_draft: space before !/?"
        if orig.strip() and len(_LAT_RE.findall(orig)) >= 3 and orig.strip() == trans.strip() and not _CYR_RE.search(trans):
            return "FN", "ai_single_reviewer_draft: untranslated copied original"
        return "TN", "ai_single_reviewer_draft: no objective structural defect"

    if rule == "technical.space_before_punctuation":
        return ("TP", "ai_single_reviewer_draft: space before !/? present") if _SPACE_PUNCT_RE.search(trans) else ("FP", "ai_single_reviewer_draft: no space before !/?")

    if rule == "technical.placeholder_mismatch":
        orig_ph = Counter(_PRINTF_RE.findall(orig)) + Counter(_BRACE_RE.findall(orig))
        trans_ph = Counter(_PRINTF_RE.findall(trans)) + Counter(_BRACE_RE.findall(trans))
        if orig_ph != trans_ph and (orig_ph or trans_ph):
            return "TP", "ai_single_reviewer_draft: real format/brace token mismatch"
        return "FP", "ai_single_reviewer_draft: non-format identifier token"

    if rule == "technical.copied_original":
        if " - " in orig and any(w in orig.lower() for w in ("song", "gigolo", "unusual", "love")):
            return "FP", "ai_single_reviewer_draft: likely song title"
        if re.search(r"\b(?:dummy|test|temp|unused|script effect)\b", orig, re.IGNORECASE):
            return "FP", "ai_single_reviewer_draft: technical placeholder/effect label"
        if len(_LAT_RE.findall(orig)) >= 2 and orig.strip().casefold() == trans.strip().casefold():
            return "TP", "ai_single_reviewer_draft: untranslated multi-word string"
        return "unclear", "ai_single_reviewer_draft: short/ambiguous copied string"

    if rule == "technical.untranslated_fragment":
        if frag and re.fullmatch(r"[A-Z0-9_\-./]+", frag.strip()):
            return "FP", "ai_single_reviewer_draft: identifier/code token"
        if len(_LAT_RE.findall(frag)) >= 2:
            return "TP", "ai_single_reviewer_draft: untranslated English phrase"
        return "unclear", "ai_single_reviewer_draft: single latin word (possible lore/name)"

    if rule == "semantic.number_mismatch":
        o_nums = set(_DIGITS_RE.findall(orig))
        t_nums = set(_DIGITS_RE.findall(trans))
        if o_nums - t_nums:
            words = set(re.findall(r"[а-яё]+", trans.casefold()))
            if words & _RU_NUM_WORDS:
                return "FP", "ai_single_reviewer_draft: number written as Russian word"
            return "TP", f"ai_single_reviewer_draft: missing digit(s) {sorted(o_nums - t_nums)}"
        return "FP", "ai_single_reviewer_draft: digits match"

    if rule == "semantic.question_lost":
        if "?" in orig and "?" not in trans:
            return "TP", "ai_single_reviewer_draft: question mark dropped"
        return "FP", "ai_single_reviewer_draft: question mark present"

    if rule == "game_rules.formal_player_address":
        return ("TP", "ai_single_reviewer_draft: formal вы/ваш detected (check plurality)") if _RU_VY_RE.search(trans) else ("FP", "ai_single_reviewer_draft: no вы/ваш")

    return "unclear", f"ai_single_reviewer_draft: requires full human/context review ({rule})"


def main() -> None:
    with SRC_CSV.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    totals: Counter[str] = Counter()
    by_game: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)

    for row in rows:
        label, note = review_row(row)
        row["reviewer_1_label"] = label
        row["reviewer_2_label"] = ""
        row["reviewer_notes"] = note
        totals[label] += 1
        by_game[row["game"]][label] += 1
        if row["rule"]:
            by_rule[row["rule"]][label] += 1

    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    tp, fp, fn, tn = totals["TP"], totals["FP"], totals["FN"], totals["TN"]
    report = {
        "task": "QA-A11",
        "reviewer_type": "ai_single_reviewer_draft",
        "note": "reviewer_2_label intentionally left empty for real human second reviewer",
        "total_rows": len(rows),
        "totals": dict(totals),
        "objective_precision_ci95": wilson_ci(tp, tp + fp),
        "objective_recall_ci95": wilson_ci(tp, tp + fn),
        "objective_fpr_ci95": wilson_ci(fp, fp + tn),
        "by_game": {g: dict(c) for g, c in sorted(by_game.items())},
        "by_rule": {
            r: {"counts": dict(c), "precision_ci95": wilson_ci(c["TP"], c["TP"] + c["FP"])}
            for r, c in sorted(by_rule.items())
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
