from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from mod_translation_qa.core.engine import QAEngine

_REPO_ROOT = Path(__file__).resolve().parent.parent
_VALIDATOR_PATH = _REPO_ROOT / "scripts" / "validate_stage10_2.py"
_SPEC = importlib.util.spec_from_file_location("validate_stage10_2", _VALIDATOR_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_VALIDATOR = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_VALIDATOR)

_FIXTURES_PATH = _REPO_ROOT / "tests" / "regression" / "stage10_2_positive_fixtures.json"


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def test_stage10_2_row_validator_enforces_second_reviewer_and_provenance() -> None:
    valid_row = {
        "corpus": "orden",
        "snapshot_sha256": "abc123",
        "defect_id": "def_00001",
        "record_uid": "INFO|1|EDID|NAM1|0",
        "record_ordinal": 1,
        "analyzer": "semantic",
        "rule_id": "negation_lost",
        "original": "Do not go.",
        "translation": "Иди.",
        "label": "неясно",
        "rationale": "Спорный случай без второго проверяющего.",
        "source": "оригинал XML",
        "reviewer_provenance": "ai_single_reviewer_draft",
        "second_reviewer": None,
        "disputed": True,
    }
    assert _VALIDATOR.validate_labeled_row(valid_row, is_issue=True) == []

    # Disputed without second_reviewer CANNOT be confirmed
    bad_disputed = dict(valid_row, label="ошибка подтверждена")
    errs = _VALIDATOR.validate_labeled_row(bad_disputed, is_issue=True)
    assert any("second_reviewer" in e for e in errs)

    # Unreviewed provenance must fail
    bad_prov = dict(valid_row, reviewer_provenance="unreviewed")
    errs_prov = _VALIDATOR.validate_labeled_row(bad_prov, is_issue=True)
    assert any("reviewer_provenance" in e for e in errs_prov)

    # Unknown label must fail
    bad_label = dict(valid_row, label="точно баг")
    errs_lbl = _VALIDATOR.validate_labeled_row(bad_label, is_issue=True)
    assert any("invalid label" in e for e in errs_lbl)


def test_stage10_2_positive_and_contrastive_recall_fixtures(tmp_path: Path) -> None:
    payload = json.loads(_FIXTURES_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) >= 20

    engine = QAEngine(profile="oblivion")

    known_gaps: list[str] = []
    for idx, case in enumerate(cases):
        xml_file = tmp_path / f"{case['case_id']}.xml"
        xml_file.write_text(
            '<?xml version="1.0" encoding="utf-8"?>'
            "<DocumentElement>"
            f"<ESP><ID>{idx + 1:08X}</ID><GRUP>{case['grup']}</GRUP>"
            f"<CHAMP>{case['champ']}</CHAMP><EDID>{case['edid']}</EDID>"
            f"<INDEX>1</INDEX><STATUS>{case['status']}</STATUS>"
            f"<ORIGINAL>{_xml_escape(case['original'])}</ORIGINAL>"
            f"<TRADUIT>{_xml_escape(case['translation'])}</TRADUIT></ESP>"
            "</DocumentElement>",
            encoding="utf-8",
        )
        result = engine.check_project(
            xml_file,
            analyzers={"technical", "semantic"},
            only_translated=False,
            progress=False,
        )
        fired_rules = {issue.rule_id for issue in result.issues}
        rule_id = case["rule_id"]
        if case.get("known_gap_fn"):
            # Tracked real corpus FN gap — assert it is explicitly documented as a gap
            known_gaps.append(case["case_id"])
            continue
        if case["expected_hit"]:
            assert rule_id in fired_rules, (
                f"Expected positive fixture {case['case_id']} to fire {rule_id}, got {sorted(fired_rules)}"
            )
        else:
            assert rule_id not in fired_rules, (
                f"Expected clean control {case['case_id']} NOT to fire {rule_id}, got {sorted(fired_rules)}"
            )

    assert not known_gaps

