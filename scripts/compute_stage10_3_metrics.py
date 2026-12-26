from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from mod_translation_qa.core.engine import QAEngine

Z_95 = 1.959963984540054

# Pre-defined group units for group-level rules (Stage 10.3 requirement)
GROUP_RULE_UNITS: dict[tuple[str, str], str] = {
    ("consistency", "term_inconsistency"): "group:normalized_source_term",
    ("consistency", "duplicate_inconsistency"): "group:normalized_original_text",
    ("context_plot", "plot_conflict"): "group:entity_fact_pair",
    ("context_plot", "gender_conflict"): "group:speaker_entity",
}

STRUCTURAL_RULES = frozenset({
    "placeholder_mismatch",
    "placeholder_order_mismatch",
    "tag_mismatch",
    "tag_nesting_error",
    "line_break_mismatch",
    "book_dropcap_mismatch",
    "charset_error",
    "forbidden_glyph",
    "control_character",
    "control_marker_mismatch",
    "residual_marker",
    "empty_translation",
    "missing_traduit_field",
    "missing_record_fields",
    "invalid_status",
    "text_corruption_replacement_char",
    "text_corruption_question_marks",
    "text_corruption_mojibake",
})

HEURISTIC_UNTRANSLATED_OR_SEMANTIC_RULES = frozenset({
    "copied_original",
    "untranslated_fragment",
    "negation_lost",
    "negation_added",
    "possible_omission",
    "suspiciously_short",
    "suspiciously_long",
    "number_mismatch",
    "condition_direction_mismatch",
    "action_direction_mismatch",
    "question_lost",
})

# Pre-registered thresholds (Stage 10.1 EVALUATION_PROTOCOL.md):
# Applied to 95% Wilson CI bounds: lower bound for Precision/Recall, upper bound for FPR.
RULE_THRESHOLDS = {
    "structural": {
        "precision_ci_low_min": 0.99,
        "recall_ci_low_min": 0.99,
        "fpr_ci_high_max": 0.01,
        "allow_blocking": True,
        "basis": "wilson_95_ci_bound",
    },
    "heuristic": {
        "precision_ci_low_min": 0.90,
        "recall_ci_low_min": None,
        "fpr_ci_high_max": 0.01,
        "allow_blocking": False,
        "basis": "wilson_95_ci_bound",
    },
    "language_style": {
        "precision_ci_low_min": None,
        "recall_ci_low_min": None,
        "fpr_ci_high_max": None,
        "allow_blocking": False,
        "basis": "advisory_only",
    },
}

NON_TRANSLATABLE_CHAMPS = frozenset({"SCTX", "SCDA"})
NON_TRANSLATABLE_GRUPS = frozenset({"TES4"})


def rule_class_for(analyzer: str, rule_id: str) -> str:
    if rule_id in STRUCTURAL_RULES:
        return "structural"
    if analyzer == "semantic" or rule_id in HEURISTIC_UNTRANSLATED_OR_SEMANTIC_RULES:
        return "heuristic"
    return "language_style"


def evaluate_rule_acceptance(row: dict, observed_severities: set[str]) -> dict:
    """Evaluate a matrix row against pre-registered 95% CI thresholds."""
    rclass = rule_class_for(row["analyzer"], row["rule_id"])
    spec = RULE_THRESHOLDS[rclass]
    p_low = row["precision"]["ci95_low"]
    r_low = row["recall"]["ci95_low"]
    f_high = row["fpr"]["ci95_high"]

    is_blocking = "error" in observed_severities
    if rclass == "language_style":
        return {
            "rule_class": rclass,
            "threshold_basis": spec["basis"],
            "blocking_allowed": False,
            "observed_blocking": is_blocking,
            "acceptance_status": "информационный режим",
            "action": "оставить неблокирующей подсказкой; требуется расширенная разметка человеком",
            "reasons": ["класс правил language_style оценивается как неблокирующая рекомендация"],
        }

    reasons: list[str] = []
    insufficient = False
    failed = False

    if not spec["allow_blocking"] and is_blocking:
        failed = True
        reasons.append("недопустимая блокирующая серьёзность error для эвристического правила")

    p_min = spec["precision_ci_low_min"]
    if p_min is not None:
        if not isinstance(p_low, (int, float)):
            insufficient = True
            reasons.append("нет данных для Precision")
        elif p_low < p_min:
            # Distinguish genuine low point estimate vs small-sample wide CI
            p_val = row["precision"]["value"]
            if isinstance(p_val, (int, float)) and p_val < p_min:
                failed = True
                reasons.append(f"Precision {p_val*100:.1f}% (НИ {p_low*100:.1f}%) < {p_min*100:.0f}%")
            else:
                insufficient = True
                reasons.append(f"малая выборка: НИ Precision {p_low*100:.1f}% < {p_min*100:.0f}%")

    r_min = spec["recall_ci_low_min"]
    if r_min is not None:
        if not isinstance(r_low, (int, float)):
            insufficient = True
            reasons.append("нет данных для Recall (нужны положительные примеры)")
        elif r_low < r_min:
            r_val = row["recall"]["value"]
            if isinstance(r_val, (int, float)) and r_val < r_min:
                failed = True
                reasons.append(f"Recall {r_val*100:.1f}% (НИ {r_low*100:.1f}%) < {r_min*100:.0f}%")
            else:
                insufficient = True
                reasons.append(f"малая выборка: НИ Recall {r_low*100:.1f}% < {r_min*100:.0f}%")

    f_max = spec["fpr_ci_high_max"]
    if f_max is not None:
        if not isinstance(f_high, (int, float)):
            insufficient = True
            reasons.append("нет данных для FPR")
        elif f_high > f_max:
            f_val = row["fpr"]["value"]
            if isinstance(f_val, (int, float)) and f_val > f_max:
                failed = True
                reasons.append(f"FPR {f_val*100:.1f}% (ВИ {f_high*100:.1f}%) > {f_max*100:.0f}%")
            else:
                insufficient = True
                reasons.append(f"малая выборка: ВИ FPR {f_high*100:.1f}% > {f_max*100:.0f}%")

    if failed:
        status = "не принято — не достигает порога"
        action = "доработать правило или перевести в информационный/выключенный по умолчанию режим"
    elif insufficient:
        status = "не принято — недостаточно данных"
        action = "увеличить выборку положительных/контрольных записей; не закрывать формулировкой «ошибок не найдено»"
    else:
        status = "принято"
        action = "оставить включённым по умолчанию"

    return {
        "rule_class": rclass,
        "threshold_basis": spec["basis"],
        "blocking_allowed": spec["allow_blocking"],
        "observed_blocking": is_blocking,
        "acceptance_status": status,
        "action": action,
        "reasons": reasons,
    }


def compute_warning_and_defect_summary(
    *,
    corpus: str,
    issue_rows: list[dict],
    unflagged_rows: list[dict],
) -> dict:
    """
    Count Precision and Recall separately for:
      1) individual warnings (issue_id)
      2) unique defects (defect_id)
    No TN is invented for the open set of possible defects.
    One-to-one matching: each defect_id counts at most once.
    """
    w_tp = sum(1 for r in issue_rows if r.get("label") == "ошибка подтверждена")
    w_fp = sum(1 for r in issue_rows if r.get("label") == "корректный перевод")
    w_prob = sum(1 for r in issue_rows if r.get("label") == "ошибка вероятна")
    w_rec = sum(1 for r in issue_rows if r.get("label") == "рекомендация")
    w_unc = sum(1 for r in issue_rows if r.get("label") == "неясно")

    # Collapse warnings sharing the same defect_id (no double counting)
    priority = {
        "ошибка подтверждена": 5,
        "ошибка вероятна": 4,
        "неясно": 3,
        "рекомендация": 2,
        "корректный перевод": 1,
    }
    by_defect: dict[str, str] = {}
    for r in issue_rows:
        did = str(r.get("defect_id") or r.get("issue_id") or r.get("record_uid"))
        lbl = str(r.get("label") or "")
        if did not in by_defect or priority.get(lbl, 0) > priority.get(by_defect[did], 0):
            by_defect[did] = lbl

    d_tp = sum(1 for lbl in by_defect.values() if lbl == "ошибка подтверждена")
    d_fp = sum(1 for lbl in by_defect.values() if lbl == "корректный перевод")
    d_prob = sum(1 for lbl in by_defect.values() if lbl == "ошибка вероятна")
    d_rec = sum(1 for lbl in by_defect.values() if lbl == "рекомендация")
    d_unc = sum(1 for lbl in by_defect.values() if lbl == "неясно")

    # Missed defects from verified unflagged sample (weighted and raw)
    fn_raw = 0
    fn_weighted = 0.0
    for u in unflagged_rows:
        missed = u.get("missed_defects") or []
        if missed:
            w = float(u.get("stratum_weight") or 1.0)
            fn_raw += len(missed)
            fn_weighted += w * len(missed)

    w_prec = format_metric(w_tp, w_tp + w_fp, w_tp + w_fp)
    d_prec = format_metric(d_tp, d_tp + d_fp, d_tp + d_fp)
    # Recall against observed reference defects (TN is intentionally omitted: open set)
    w_rec_m = format_metric(w_tp, w_tp + fn_weighted, w_tp + fn_raw)
    d_rec_m = format_metric(d_tp, d_tp + fn_weighted, d_tp + fn_raw)

    return {
        "corpus": corpus,
        "tn_policy": "не вычисляется (открытое множество возможных дефектов)",
        "warnings": {
            "total": len(issue_rows),
            "TP": w_tp,
            "FP": w_fp,
            "probable": w_prob,
            "recommendation": w_rec,
            "unclear": w_unc,
            "FN_raw": fn_raw,
            "FN_weighted": round(fn_weighted, 4),
            "precision": w_prec,
            "recall_observed": w_rec_m,
        },
        "unique_defects": {
            "total": len(by_defect),
            "TP": d_tp,
            "FP": d_fp,
            "probable": d_prob,
            "recommendation": d_rec,
            "unclear": d_unc,
            "FN_raw": fn_raw,
            "FN_weighted": round(fn_weighted, 4),
            "precision": d_prec,
            "recall_observed": d_rec_m,
        },
    }


def evaluate_positive_fixtures(fixtures_path: Path, tmp_dir: Path) -> dict:
    """Evaluate synthetic/contrastive positive fixtures separately from real corpora."""
    payload = json.loads(fixtures_path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    engine = QAEngine(profile=payload.get("profile", "oblivion"))
    tmp_dir.mkdir(parents=True, exist_ok=True)

    by_rule: dict[tuple[str, str], dict] = defaultdict(lambda: {"TP": 0, "FP": 0, "FN": 0, "TN": 0, "known_gaps": []})
    total_tp = total_fp = total_fn = total_tn = 0

    for idx, case in enumerate(cases):
        xml_file = tmp_dir / f"{case['case_id']}.xml"
        xml_file.write_text(
            '<?xml version="1.0" encoding="utf-8"?>'
            "<DocumentElement>"
            f"<ESP><ID>{idx + 1:08X}</ID><GRUP>{case['grup']}</GRUP>"
            f"<CHAMP>{case['champ']}</CHAMP><EDID>{case['edid']}</EDID>"
            f"<INDEX>1</INDEX><STATUS>{case['status']}</STATUS>"
            f"<ORIGINAL>{xml_escape(case['original'])}</ORIGINAL>"
            f"<TRADUIT>{xml_escape(case['translation'])}</TRADUIT></ESP>"
            "</DocumentElement>",
            encoding="utf-8",
        )
        result = engine.check_project(
            xml_file,
            analyzers={"technical", "semantic"},
            only_translated=False,
            progress=False,
        )
        fired = {i.rule_id for i in result.issues}
        hit = case["rule_id"] in fired
        bucket = by_rule[(case["analyzer"], case["rule_id"])]
        if case["expected_hit"]:
            if hit:
                bucket["TP"] += 1
                total_tp += 1
            else:
                bucket["FN"] += 1
                total_fn += 1
                if case.get("known_gap_fn"):
                    bucket["known_gaps"].append(case["case_id"])
        else:
            if hit:
                bucket["FP"] += 1
                total_fp += 1
            else:
                bucket["TN"] += 1
                total_tn += 1

    rules_out = []
    for (analyzer, rule_id), b in sorted(by_rule.items()):
        rules_out.append({
            "analyzer": analyzer,
            "rule_id": rule_id,
            "TP": b["TP"],
            "FP": b["FP"],
            "FN": b["FN"],
            "TN": b["TN"],
            "known_gaps": b["known_gaps"],
            "precision": format_metric(b["TP"], b["TP"] + b["FP"], b["TP"] + b["FP"]),
            "recall": format_metric(b["TP"], b["TP"] + b["FN"], b["TP"] + b["FN"]),
            "fpr": format_metric(b["FP"], b["FP"] + b["TN"], b["FP"] + b["TN"]),
        })

    return {
        "source": str(fixtures_path.name),
        "dataset_type": "synthetic_and_contrastive_fixtures",
        "total_cases": len(cases),
        "totals": {
            "TP": total_tp,
            "FP": total_fp,
            "FN": total_fn,
            "TN": total_tn,
            "precision": format_metric(total_tp, total_tp + total_fp, total_tp + total_fp),
            "recall": format_metric(total_tp, total_tp + total_fn, total_tp + total_fn),
            "fpr": format_metric(total_fp, total_fp + total_tn, total_fp + total_tn),
        },
        "by_rule": rules_out,
    }


def export_sanitized_labeling(
    *,
    labeling_dir: Path,
    corpora: list[str],
    out_json: Path,
    out_csv: Path,
) -> int:
    """Export labeling metadata WITHOUT full corpus ORIGINAL/TRADUIT text."""
    records: list[dict] = []
    for cname in corpora:
        for row in (
            json.loads(line)
            for line in (labeling_dir / f"{cname}_issues_labeled.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ):
            records.append({
                "corpus": cname,
                "kind": "flagged_issue",
                "snapshot_sha256": row["snapshot_sha256"],
                "defect_id": row["defect_id"],
                "record_uid": row["record_uid"],
                "record_ordinal": row["record_ordinal"],
                "analyzer": row["analyzer"],
                "rule_id": row["rule_id"],
                "severity": row.get("severity", ""),
                "label": row["label"],
                "reviewer_provenance": row["reviewer_provenance"],
                "disputed": bool(row.get("disputed", False)),
                "second_reviewer": row.get("second_reviewer") or "",
                "stratum": "",
                "stratum_weight": 1.0,
                "missed_defects_count": 0,
                "source": row["source"],
            })
        for row in (
            json.loads(line)
            for line in (labeling_dir / f"{cname}_unflagged_labeled.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ):
            records.append({
                "corpus": cname,
                "kind": "unflagged_control",
                "snapshot_sha256": row["snapshot_sha256"],
                "defect_id": "",
                "record_uid": row["record_uid"],
                "record_ordinal": row["record_ordinal"],
                "analyzer": "",
                "rule_id": "",
                "severity": "",
                "label": row["label"],
                "reviewer_provenance": row["reviewer_provenance"],
                "disputed": bool(row.get("disputed", False)),
                "second_reviewer": row.get("second_reviewer") or "",
                "stratum": row["stratum"],
                "stratum_weight": row["stratum_weight"],
                "missed_defects_count": len(row.get("missed_defects") or []),
                "source": row["source"],
            })

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(
        json.dumps(
            {
                "schema_version": "10.3",
                "contains_corpus_text": False,
                "row_count": len(records),
                "rows": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    fieldnames = list(records[0].keys()) if records else []
    with out_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    return len(records)


def wilson_ci_95(successes: float, trials: float) -> tuple[float, float] | None:
    """95% Wilson score interval; returns None when trials <= 0."""
    if trials <= 0:
        return None
    p = max(0.0, min(1.0, successes / trials))
    z2 = Z_95 * Z_95
    denom = 1.0 + z2 / trials
    center = (p + z2 / (2.0 * trials)) / denom
    half = (Z_95 * math.sqrt((p * (1.0 - p) / trials) + (z2 / (4.0 * trials * trials)))) / denom
    return (round(max(0.0, center - half), 6), round(min(1.0, center + half), 6))


def kish_effective_n(weights: list[float]) -> float:
    """Kish's effective sample size for weighted observations: (sum w)^2 / sum(w^2)."""
    if not weights:
        return 0.0
    sw = sum(weights)
    sw2 = sum(w * w for w in weights)
    if sw2 <= 0:
        return 0.0
    return (sw * sw) / sw2


def is_record_applicable(analyzer: str, rule_id: str, record: dict) -> bool:
    """Apply Stage 10.1/10.3 rule applicability definitions on raw XML records."""
    grup = str(record.get("grup") or "").strip().upper()
    champ = str(record.get("champ") or "").strip().upper()
    orig = str(record.get("original") or "").strip()
    trad = str(record.get("translation") or "").strip()
    edid = str(record.get("edid") or "").strip()

    is_service = grup in NON_TRANSLATABLE_GRUPS or champ in NON_TRANSLATABLE_CHAMPS

    if analyzer == "technical":
        if rule_id in {"empty_translation", "missing_traduit_field", "untranslated_status_zero"}:
            return not is_service and bool(orig)
        if rule_id == "book_dropcap_mismatch":
            return grup == "BOOK" and champ == "DESC" and bool(trad)
        if rule_id in {"placeholder_mismatch", "placeholder_order_mismatch", "line_break_mismatch"}:
            return grup not in NON_TRANSLATABLE_GRUPS and bool(trad)
        if rule_id in {"copied_original", "untranslated_fragment"}:
            if is_service or not trad:
                return False
            if grup == "DIAL" and champ == "FULL" and (edid == "GREETING" or orig == edid):
                return False
            return True
        return not is_service and bool(trad)

    if analyzer == "semantic":
        return not is_service and bool(orig) and bool(trad)

    # spelling, grammar, morphology, syntax, style, terminology, game_rules, consistency, context_plot
    return not is_service and bool(trad)


def observation_unit_for(analyzer: str, rule_id: str) -> str:
    return GROUP_RULE_UNITS.get((analyzer, rule_id), "record")


def collapse_flagged_by_record(issue_rows: list[dict]) -> dict[tuple[str, str, str], dict]:
    """
    Collapse multiple findings of the same (analyzer, rule_id) on one record into a single
    record-level observation.
    Priority: ошибка подтверждена > ошибка вероятна > неясно > рекомендация > корректный перевод.
    """
    priority = {
        "ошибка подтверждена": 5,
        "ошибка вероятна": 4,
        "неясно": 3,
        "рекомендация": 2,
        "корректный перевод": 1,
    }
    collapsed: dict[tuple[str, str, str], dict] = {}
    for row in issue_rows:
        key = (str(row["analyzer"]), str(row["rule_id"]), str(row["record_uid"]))
        lbl = str(row["label"])
        prev = collapsed.get(key)
        if prev is None or priority.get(lbl, 0) > priority.get(prev["label"], 0):
            collapsed[key] = {
                "analyzer": key[0],
                "rule_id": key[1],
                "record_uid": key[2],
                "label": lbl,
                "reviewer_provenance": row.get("reviewer_provenance", "unknown"),
                "finding_count": (prev["finding_count"] + 1) if prev else 1,
            }
        else:
            prev["finding_count"] += 1
    return collapsed


def format_metric(num: float, den: float, ci_trials: float) -> dict:
    if den <= 0:
        return {
            "value": "нет данных",
            "ci95_low": "нет данных",
            "ci95_high": "нет данных",
        }
    val = num / den
    ci = wilson_ci_95(val * ci_trials, ci_trials)
    assert ci is not None
    return {
        "value": round(val, 6),
        "ci95_low": ci[0],
        "ci95_high": ci[1],
    }


def compute_corpus_matrix(
    *,
    profile_id: str,
    corpus: str,
    mode: str,
    issue_rows: list[dict],
    unflagged_rows: list[dict],
) -> list[dict]:
    """Compute per-(profile, analyzer, rule_id) confusion matrix and 95% CIs for one corpus."""
    collapsed = collapse_flagged_by_record(issue_rows)

    # Collect all rules observed either in flagged findings or in unflagged missed_defects
    rules: set[tuple[str, str]] = {(v["analyzer"], v["rule_id"]) for v in collapsed.values()}
    for urow in unflagged_rows:
        for md in urow.get("missed_defects") or []:
            rules.add((str(md["analyzer"]), str(md["rule_id"])))

    results: list[dict] = []
    for analyzer, rule_id in sorted(rules):
        # 1. Flagged records (census: weight = 1.0)
        tp = fp = flagged_unclear = flagged_probable = flagged_rec = 0
        provenances: set[str] = set()
        for (an, rl, _uid), obs in collapsed.items():
            if an != analyzer or rl != rule_id:
                continue
            provenances.add(obs["reviewer_provenance"])
            lbl = obs["label"]
            if lbl == "ошибка подтверждена":
                tp += 1
            elif lbl == "ошибка вероятна":
                flagged_probable += 1
            elif lbl == "корректный перевод":
                fp += 1
            elif lbl == "рекомендация":
                flagged_rec += 1
            elif lbl == "неясно":
                flagged_unclear += 1

        # 2. Unflagged applicable records (stratified sample with weights)
        tn_raw = fn_raw = unflagged_unclear_raw = unflagged_unreviewed_raw = 0
        tn_weighted = fn_weighted = unflagged_unclear_weighted = 0.0
        unflagged_weights: list[float] = []
        fn_weights: list[float] = []
        tn_weights: list[float] = []
        is_census_unflagged = True

        for urow in unflagged_rows:
            if not is_record_applicable(analyzer, rule_id, urow):
                continue
            lbl = str(urow.get("label") or "").strip()
            prov = str(urow.get("reviewer_provenance") or "unreviewed").strip()
            # QA02: Count ONLY independently verified examples within this rule's scope.
            # 'не проверено', empty label, 'unreviewed', or AI drafts MUST NEVER inflate TN.
            verified_provs = {"human_verified", "human_double_verified"}
            if analyzer == "technical":
                verified_provs.add("objective_structural_check")
            scope = urow.get("verification_scope")
            if isinstance(scope, list) and scope:
                rule_token = f"{analyzer}:{rule_id}"
                if rule_token not in scope and analyzer not in scope and "*" not in scope:
                    unflagged_unreviewed_raw += 1
                    continue
            if not lbl or lbl == "не проверено" or prov not in verified_provs:
                unflagged_unreviewed_raw += 1
                continue

            w = float(urow.get("stratum_weight") or 1.0)
            if w < 1.0:
                raise ValueError(f"Invalid stratum_weight < 1.0: {w}")
            if abs(w - 1.0) > 1e-6:
                is_census_unflagged = False
            unflagged_weights.append(w)

            missed_for_rule = any(
                str(md.get("analyzer")) == analyzer and str(md.get("rule_id")) == rule_id
                for md in (urow.get("missed_defects") or [])
            )
            if missed_for_rule:
                fn_raw += 1
                fn_weighted += w
                fn_weights.append(w)
            elif lbl == "неясно":
                unflagged_unclear_raw += 1
                unflagged_unclear_weighted += w
            elif lbl in {"корректный перевод", "рекомендация"}:
                tn_raw += 1
                tn_weighted += w
                tn_weights.append(w)
            else:
                # Confirmed/probable error for a *different* rule still counts as TN for *this* rule
                tn_raw += 1
                tn_weighted += w
                tn_weights.append(w)

        verified_unflagged_applicable = tn_raw + fn_raw

        # Precision: census on flagged (TP / (TP + FP))
        prec_den = tp + fp
        precision = format_metric(tp, prec_den, prec_den)

        # Guard: never substitute Recall with flagged-only share or declare FPR=0 without verified unflagged records
        if verified_unflagged_applicable == 0:
            no_unflagged = {
                "value": "нет данных",
                "ci95_low": "нет данных",
                "ci95_high": "нет данных",
                "reason": "нет проверенной выборки без замечаний",
            }
            recall = dict(no_unflagged)
            fpr = dict(no_unflagged)
        else:
            recall_weights = [1.0] * tp + fn_weights
            recall_den = tp + fn_weighted
            recall_neff = kish_effective_n(recall_weights) if recall_weights else 0.0
            recall = format_metric(tp, recall_den, recall_neff)

            fpr_weights = [1.0] * fp + tn_weights
            fpr_den = fp + tn_weighted
            fpr_neff = kish_effective_n(fpr_weights) if fpr_weights else 0.0
            fpr = format_metric(fp, fpr_den, fpr_neff)

        total_flagged_records = tp + fp + flagged_probable + flagged_rec + flagged_unclear
        total_observed_raw = total_flagged_records + tn_raw + fn_raw + unflagged_unclear_raw
        unclear_raw = flagged_unclear + unflagged_unclear_raw
        unclear_rate = round(unclear_raw / total_observed_raw, 6) if total_observed_raw > 0 else "нет данных"

        results.append({
            "profile": profile_id,
            "corpus": corpus,
            "mode": mode,
            "analyzer": analyzer,
            "rule_id": rule_id,
            "observation_unit": observation_unit_for(analyzer, rule_id),
            "stratum_weighting_applied": (not is_census_unflagged) and verified_unflagged_applicable > 0,
            "ci_method_precision": "wilson_95_census",
            "ci_method_recall_fpr": "wilson_95_census" if is_census_unflagged else "wilson_95_stratified_kish_neff",
            "counts": {
                "TP": tp,
                "FP": fp,
                "FN_raw": fn_raw,
                "FN_weighted": round(fn_weighted, 4),
                "TN_raw": tn_raw,
                "TN_weighted": round(tn_weighted, 4),
                "probable_flagged": flagged_probable,
                "recommendation_flagged": flagged_rec,
                "unclear_flagged": flagged_unclear,
                "unclear_unflagged_raw": unflagged_unclear_raw,
                "unreviewed_unflagged_raw": unflagged_unreviewed_raw,
                "sample_size_flagged_records": total_flagged_records,
                "sample_size_unflagged_applicable_raw": tn_raw + fn_raw + unflagged_unclear_raw,
                "sample_size_unflagged_applicable_weighted": round(tn_weighted + fn_weighted + unflagged_unclear_weighted, 2),
                "unclear_rate": unclear_rate,
            },
            "precision": precision,
            "recall": recall,
            "fpr": fpr,
            "reviewer_provenances": sorted(provenances),
        })
    return results


def _fmt_metric_cell(m: dict) -> str:
    if m["value"] == "нет данных":
        return "нет данных"
    return f"{m['value']*100:.1f}% [{m['ci95_low']*100:.1f}–{m['ci95_high']*100:.1f}%]"


def render_markdown_report(
    matrix_rows: list[dict],
    manifest: dict,
    *,
    defect_summaries: list[dict],
    fixture_eval: dict,
) -> str:
    lines = [
        "# Матрица метрик и приёмка правил (Этап 10.3)",
        "",
        f"- **Версия QA:** `{manifest['qa_version']}` (`git {manifest['git_commit'][:10]}`)",
        f"- **Профиль:** `{manifest['profile_id']}` (`sha256:{manifest['profile_sha256'][:12]}`)",
        f"- **Seed контрольной выборки:** `{manifest['seed']}` (стратификация по `GRUP.CHAMP`)",
        "- **Пороги (зафиксированы до разметки, применяются к границам 95% ДИ Вилсона):**",
        "  - Структурные правила: НИ `Precision ≥ 99%`, НИ `Recall ≥ 99%`, ВИ `FPR ≤ 1%`, блокирующая серьёзность `error` допустима.",
        "  - Эвристики непереведённого текста и смысла: НИ `Precision ≥ 90%`, ВИ `FPR ≤ 1%`, только неблокирующая серьёзность (`warning` / `info`).",
        "  - Языковые и стилевые (`language_style`): информационный режим (неблокирующие рекомендации).",
        "- **Единица наблюдения:** 1 запись × 1 правило (`record`); для групповых правил заранее заданы единицы группы (`consistency.term_inconsistency` → `group:normalized_source_term`, `consistency.duplicate_inconsistency` → `group:normalized_original_text`, `context_plot.plot_conflict` → `group:entity_fact_pair`, `context_plot.gender_conflict` → `group:speaker_entity`).",
        "- **Отложенная выборка (holdout):** **не проведена** (все 4 текущих Oblivion-корпуса относятся к регрессионному набору; требуется минимум один ранее не просмотренный мод).",
        "",
        "## 1. Реальные корпуса: матрица `profile × analyzer × rule_id`",
        "",
        "| Корпус | Анализатор | Правило | Класс | TP | FP | FN (raw/w) | TN (raw/w) | Неясно | N | Precision (95% ДИ) | Recall (95% ДИ) | FPR (95% ДИ) | Статус приёмки |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---|---|---|",
    ]
    for row in matrix_rows:
        c = row["counts"]
        acc = row["acceptance"]
        fn_str = f"{c['FN_raw']}/{c['FN_weighted']:.1f}"
        tn_str = f"{c['TN_raw']}/{c['TN_weighted']:.1f}"
        unc_str = f"{c['unclear_rate']*100:.2f}%" if isinstance(c["unclear_rate"], float) else str(c["unclear_rate"])
        n_total = c["sample_size_flagged_records"] + c["sample_size_unflagged_applicable_raw"]
        lines.append(
            f"| {row['corpus']} | `{row['analyzer']}` | `{row['rule_id']}` | `{acc['rule_class']}` | "
            f"{c['TP']} | {c['FP']} | {fn_str} | {tn_str} | {unc_str} | {n_total} | "
            f"{_fmt_metric_cell(row['precision'])} | {_fmt_metric_cell(row['recall'])} | "
            f"{_fmt_metric_cell(row['fpr'])} | {acc['acceptance_status']} |"
        )

    lines.extend([
        "",
        "## 2. Отдельные предупреждения vs уникальные дефекты (без выдуманного TN)",
        "",
        "TN намеренно **не вычисляется** (открытое множество возможных дефектов). Сопоставление уникальных дефектов выполнено один-к-одному по `defect_id` без повторного зачёта.",
        "",
        "| Корпус | Уровень | Всего | TP | FP | Вероятных | Реком. | Неясно | FN (raw/w) | Precision (95% ДИ) | Recall по набл. эталону (95% ДИ) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ])
    for ds in defect_summaries:
        for key, label in (("warnings", "Предупреждения"), ("unique_defects", "Уникальные дефекты")):
            b = ds[key]
            lines.append(
                f"| {ds['corpus']} | {label} | {b['total']} | {b['TP']} | {b['FP']} | {b['probable']} | "
                f"{b['recommendation']} | {b['unclear']} | {b['FN_raw']}/{b['FN_weighted']:.1f} | "
                f"{_fmt_metric_cell(b['precision'])} | {_fmt_metric_cell(b['recall_observed'])} |"
            )

    ft = fixture_eval["totals"]
    lines.extend([
        "",
        "## 3. Искусственные и граничные фикстуры (отдельно от реальных корпусов)",
        "",
        f"- **Источник:** `tests/regression/{fixture_eval['source']}` ({fixture_eval['total_cases']} кейсов)",
        f"- **Итого:** TP={ft['TP']}, FP={ft['FP']}, FN={ft['FN']}, TN={ft['TN']} | "
        f"Precision={_fmt_metric_cell(ft['precision'])} | Recall={_fmt_metric_cell(ft['recall'])} | FPR={_fmt_metric_cell(ft['fpr'])}",
        "",
        "| Анализатор | Правило | TP | FP | FN | TN | Известные пропуски | Precision (95% ДИ) | Recall (95% ДИ) | FPR (95% ДИ) |",
        "|---|---|---:|---:|---:|---:|---|---|---|---|",
    ])
    for r in fixture_eval["by_rule"]:
        gaps = ", ".join(r["known_gaps"]) if r["known_gaps"] else "—"
        lines.append(
            f"| `{r['analyzer']}` | `{r['rule_id']}` | {r['TP']} | {r['FP']} | {r['FN']} | {r['TN']} | {gaps} | "
            f"{_fmt_metric_cell(r['precision'])} | {_fmt_metric_cell(r['recall'])} | {_fmt_metric_cell(r['fpr'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    protocol_root = repo_root / "qa_workspace" / "stage10_protocol"
    labeling_dir = protocol_root / "labeling_10_2"
    manifest = json.loads((protocol_root / "stage10_2_manifest.json").read_text(encoding="utf-8"))

    all_rows: list[dict] = []
    defect_summaries: list[dict] = []
    corpora_names = list(manifest["corpora"].keys())

    for cname, cinfo in manifest["corpora"].items():
        issues = [
            json.loads(line)
            for line in (labeling_dir / f"{cname}_issues_labeled.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        unflagged = [
            json.loads(line)
            for line in (labeling_dir / f"{cname}_unflagged_labeled.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        severities_by_rule: dict[tuple[str, str], set[str]] = defaultdict(set)
        for item in issues:
            if item.get("severity"):
                severities_by_rule[(str(item["analyzer"]), str(item["rule_id"]))].add(str(item["severity"]))

        rows = compute_corpus_matrix(
            profile_id=manifest["profile_id"],
            corpus=cname,
            mode=cinfo["mode"],
            issue_rows=issues,
            unflagged_rows=unflagged,
        )
        for row in rows:
            sevs = severities_by_rule.get((row["analyzer"], row["rule_id"]), set())
            row["acceptance"] = evaluate_rule_acceptance(row, sevs)
        all_rows.extend(rows)

        defect_summaries.append(
            compute_warning_and_defect_summary(
                corpus=cname,
                issue_rows=issues,
                unflagged_rows=unflagged,
            )
        )

    fixtures_path = repo_root / "tests" / "regression" / "stage10_2_positive_fixtures.json"
    fixture_eval = evaluate_positive_fixtures(fixtures_path, protocol_root / "tmp_fixtures_eval")

    sanitized_json = repo_root / "tests" / "regression" / "stage10_3_labels_sanitized.json"
    sanitized_csv = repo_root / "tests" / "regression" / "stage10_3_labels_sanitized.csv"
    exported_count = export_sanitized_labeling(
        labeling_dir=labeling_dir,
        corpora=corpora_names,
        out_json=sanitized_json,
        out_csv=sanitized_csv,
    )

    out_json = protocol_root / "stage10_3_metrics_matrix.json"
    out_json.write_text(
        json.dumps(
            {
                "schema_version": "10.3",
                "profile_id": manifest["profile_id"],
                "seed": manifest["seed"],
                "group_rule_units": {f"{k[0]}.{k[1]}": v for k, v in GROUP_RULE_UNITS.items()},
                "thresholds": RULE_THRESHOLDS,
                "holdout_status": "not_run_no_unseen_mod_corpus",
                "sanitized_label_rows_exported": exported_count,
                "rows": all_rows,
                "warning_vs_defect_summaries": defect_summaries,
                "synthetic_fixtures_evaluation": fixture_eval,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    out_md = repo_root / "docs" / "STAGE10_3_METRICS_MATRIX.md"
    out_md.write_text(
        render_markdown_report(
            all_rows,
            manifest,
            defect_summaries=defect_summaries,
            fixture_eval=fixture_eval,
        ),
        encoding="utf-8",
    )
    print(
        f"Wrote {len(all_rows)} corpus rows, {len(defect_summaries)} defect summaries, "
        f"{fixture_eval['total_cases']} fixture cases, {exported_count} sanitized label rows."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
