from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "compute_stage10_3_metrics.py"
_SPEC = importlib.util.spec_from_file_location("compute_stage10_3_metrics", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


def test_wilson_ci_95_boundaries_and_zero_trials() -> None:
    assert _MOD.wilson_ci_95(0, 0) is None
    lo0, hi0 = _MOD.wilson_ci_95(0, 100)
    assert lo0 == 0.0 and 0.03 < hi0 < 0.05
    lo1, hi1 = _MOD.wilson_ci_95(100, 100)
    assert 0.95 < lo1 < 0.97 and hi1 == 1.0


def test_collapse_flagged_deduplicates_multiple_findings_per_record() -> None:
    issues = [
        {"analyzer": "technical", "rule_id": "book_dropcap_mismatch", "record_uid": "BOOK|1|B1|DESC|1", "label": "ошибка подтверждена", "reviewer_provenance": "objective_structural_check"},
        {"analyzer": "technical", "rule_id": "book_dropcap_mismatch", "record_uid": "BOOK|1|B1|DESC|1", "label": "ошибка подтверждена", "reviewer_provenance": "objective_structural_check"},
        {"analyzer": "technical", "rule_id": "book_dropcap_mismatch", "record_uid": "BOOK|1|B1|DESC|1", "label": "корректный перевод", "reviewer_provenance": "objective_structural_check"},
    ]
    collapsed = _MOD.collapse_flagged_by_record(issues)
    assert len(collapsed) == 1
    obs = next(iter(collapsed.values()))
    assert obs["label"] == "ошибка подтверждена"
    assert obs["finding_count"] == 3


def test_matrix_zero_denominator_returns_no_data_and_respects_applicability() -> None:
    issues = [
        {"analyzer": "technical", "rule_id": "book_dropcap_mismatch", "record_uid": "BOOK|1|B1|DESC|1", "label": "корректный перевод", "reviewer_provenance": "objective_structural_check"},
        {"analyzer": "grammar", "rule_id": "lt_opredelenia", "record_uid": "INFO|2|D1|NAM1|1", "label": "рекомендация", "reviewer_provenance": "ai_single_reviewer_draft"},
    ]
    unflagged = [
        # BOOK.DESC is applicable to book_dropcap_mismatch; INFO.NAM1 is NOT
        {"grup": "BOOK", "champ": "DESC", "edid": "B2", "original": "A", "translation": "Б", "stratum_weight": 5.0, "label": "корректный перевод", "reviewer_provenance": "objective_structural_check", "missed_defects": []},
        {"grup": "INFO", "champ": "NAM1", "edid": "D2", "original": "Hi", "translation": "Привет", "stratum_weight": 2.0, "label": "корректный перевод", "reviewer_provenance": "objective_structural_check", "missed_defects": []},
        {"grup": "INFO", "champ": "SCTX", "edid": "D3", "original": "x=1", "translation": "x=1", "stratum_weight": 2.0, "label": "корректный перевод", "reviewer_provenance": "objective_structural_check", "missed_defects": []},
    ]
    rows = _MOD.compute_corpus_matrix(
        profile_id="oblivion",
        corpus="unit_test",
        mode="standalone",
        issue_rows=issues,
        unflagged_rows=unflagged,
    )
    by_rule = {r["rule_id"]: r for r in rows}

    # book_dropcap_mismatch: TP=0, FP=1, FN=0 -> Recall = 'нет данных'; TN_raw=1 (only BOOK.DESC), TN_weighted=5.0
    dc = by_rule["book_dropcap_mismatch"]
    assert dc["counts"]["TP"] == 0
    assert dc["counts"]["FP"] == 1
    assert dc["counts"]["TN_raw"] == 1
    assert dc["counts"]["TN_weighted"] == 5.0
    assert dc["recall"]["value"] == "нет данных"
    assert dc["precision"]["value"] == 0.0
    assert dc["ci_method_recall_fpr"] == "wilson_95_stratified_kish_neff"

    # lt_opredelenia (analyzer=grammar): per QA02, objective_structural_check MUST NOT count as TN for grammar rules.
    opr = by_rule["lt_opredelenia"]
    assert opr["precision"]["value"] == "нет данных"
    assert opr["recall"]["value"] == "нет данных"
    assert opr["counts"]["TN_raw"] == 0
    assert opr["counts"]["unreviewed_unflagged_raw"] == 2  # BOOK.DESC + INFO.NAM1, excluding SCTX


def test_group_rule_units_are_predefined() -> None:
    assert _MOD.observation_unit_for("consistency", "term_inconsistency") == "group:normalized_source_term"
    assert _MOD.observation_unit_for("consistency", "duplicate_inconsistency") == "group:normalized_original_text"
    assert _MOD.observation_unit_for("technical", "placeholder_mismatch") == "record"


def test_unverified_corpus_never_claims_recall_100_or_fpr_zero() -> None:
    issues = [
        {"analyzer": "technical", "rule_id": "copied_original", "record_uid": "INFO|1|D1|NAM1|1", "label": "ошибка подтверждена", "reviewer_provenance": "objective_structural_check"},
    ]
    # Unreviewed unflagged records MUST NOT count as TN
    unreviewed_unflagged = [
        {"grup": "INFO", "champ": "NAM1", "edid": "D2", "original": "Hi", "translation": "Привет", "stratum_weight": 10.0, "label": "", "reviewer_provenance": "unreviewed", "missed_defects": []},
    ]
    rows = _MOD.compute_corpus_matrix(
        profile_id="oblivion",
        corpus="unverified",
        mode="standalone",
        issue_rows=issues,
        unflagged_rows=unreviewed_unflagged,
    )
    row = rows[0]
    assert row["precision"]["value"] == 1.0
    assert row["counts"]["TN_raw"] == 0
    assert row["counts"]["unreviewed_unflagged_raw"] == 1
    assert row["recall"]["value"] == "нет данных"
    assert row["fpr"]["value"] == "нет данных"


def test_stratified_weights_affect_recall_and_fpr() -> None:
    issues = [
        {"analyzer": "technical", "rule_id": "copied_original", "record_uid": "INFO|1|D1|NAM1|1", "label": "ошибка подтверждена", "reviewer_provenance": "objective_structural_check"},
        {"analyzer": "technical", "rule_id": "copied_original", "record_uid": "INFO|2|D2|NAM1|1", "label": "корректный перевод", "reviewer_provenance": "objective_structural_check"},
    ]
    unflagged = [
        {"grup": "INFO", "champ": "NAM1", "edid": "D3", "original": "A", "translation": "A", "stratum_weight": 9.0, "label": "ошибка подтверждена", "reviewer_provenance": "objective_structural_check", "missed_defects": [{"analyzer": "technical", "rule_id": "copied_original"}]},
        {"grup": "INFO", "champ": "NAM1", "edid": "D4", "original": "B", "translation": "Б", "stratum_weight": 9.0, "label": "корректный перевод", "reviewer_provenance": "objective_structural_check", "missed_defects": []},
    ]
    row = _MOD.compute_corpus_matrix(
        profile_id="oblivion",
        corpus="weighted",
        mode="standalone",
        issue_rows=issues,
        unflagged_rows=unflagged,
    )[0]
    assert row["stratum_weighting_applied"] is True
    # TP=1, FN_weighted=9.0 -> Recall = 1 / 10 = 0.1 (not unweighted 0.5)
    assert row["recall"]["value"] == 0.1
    # FP=1, TN_weighted=9.0 -> FPR = 1 / 10 = 0.1 (not unweighted 0.5)
    assert row["fpr"]["value"] == 0.1


def test_warning_vs_defect_summary_never_invents_tn_and_deduplicates_defect_id() -> None:
    issues = [
        {"defect_id": "d1", "issue_id": "i1", "record_uid": "BOOK|1|B|DESC|1", "label": "ошибка подтверждена"},
        {"defect_id": "d1", "issue_id": "i2", "record_uid": "BOOK|1|B|DESC|1", "label": "ошибка подтверждена"},
        {"defect_id": "d2", "issue_id": "i3", "record_uid": "INFO|2|D|NAM1|1", "label": "корректный перевод"},
    ]
    unflagged = [
        {"stratum_weight": 5.0, "missed_defects": [{"analyzer": "technical", "rule_id": "book_dropcap_mismatch"}]},
    ]
    summary = _MOD.compute_warning_and_defect_summary(
        corpus="test",
        issue_rows=issues,
        unflagged_rows=unflagged,
    )
    assert "TN" not in summary["warnings"]
    assert "TN" not in summary["unique_defects"]
    assert summary["warnings"]["total"] == 3
    assert summary["warnings"]["TP"] == 2
    assert summary["unique_defects"]["total"] == 2
    assert summary["unique_defects"]["TP"] == 1
    assert summary["unique_defects"]["FN_raw"] == 1
    assert summary["unique_defects"]["FN_weighted"] == 5.0


def test_evaluate_rule_acceptance_distinguishes_failed_insufficient_and_passed() -> None:
    passed_row = {
        "analyzer": "technical",
        "rule_id": "placeholder_mismatch",
        "precision": {"value": 1.0, "ci95_low": 0.992, "ci95_high": 1.0},
        "recall": {"value": 1.0, "ci95_low": 0.991, "ci95_high": 1.0},
        "fpr": {"value": 0.0, "ci95_low": 0.0, "ci95_high": 0.005},
    }
    assert _MOD.evaluate_rule_acceptance(passed_row, {"error"})["acceptance_status"] == "принято"

    small_sample_row = {
        "analyzer": "technical",
        "rule_id": "placeholder_mismatch",
        "precision": {"value": 1.0, "ci95_low": 0.56, "ci95_high": 1.0},
        "recall": {"value": 1.0, "ci95_low": 0.56, "ci95_high": 1.0},
        "fpr": {"value": 0.0, "ci95_low": 0.0, "ci95_high": 0.02},
    }
    assert _MOD.evaluate_rule_acceptance(small_sample_row, {"error"})["acceptance_status"] == "не принято — недостаточно данных"

    failed_row = {
        "analyzer": "semantic",
        "rule_id": "negation_added",
        "precision": {"value": 0.0, "ci95_low": 0.0, "ci95_high": 0.11},
        "recall": {"value": "нет данных", "ci95_low": "нет данных", "ci95_high": "нет данных"},
        "fpr": {"value": 0.077, "ci95_low": 0.051, "ci95_high": 0.114},
    }
    assert _MOD.evaluate_rule_acceptance(failed_row, {"info"})["acceptance_status"] == "не принято — не достигает порога"

    blocking_heuristic = dict(passed_row, analyzer="semantic", rule_id="negation_lost")
    assert _MOD.evaluate_rule_acceptance(blocking_heuristic, {"error"})["acceptance_status"] == "не принято — не достигает порога"


def test_sanitized_labeling_export_contains_no_corpus_text() -> None:
    sanitized_path = Path(__file__).resolve().parent / "regression" / "stage10_3_labels_sanitized.json"
    data = json.loads(sanitized_path.read_text(encoding="utf-8"))
    assert data["contains_corpus_text"] is False
    assert data["row_count"] == 1244
    sample = data["rows"][0]
    assert "original" not in sample
    assert "translation" not in sample
    assert "original_fragment" not in sample


