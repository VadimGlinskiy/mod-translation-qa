from __future__ import annotations

import importlib.util
from pathlib import Path

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import Severity

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO_ROOT / "scripts" / "evaluate_stage10_5_analyzers.py"
_SPEC = importlib.util.spec_from_file_location("evaluate_stage10_5_analyzers", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_EVAL = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_EVAL)


def test_stage10_5_core_offline_analyzers_on_both_profiles() -> None:
    golden_path = _REPO_ROOT / "tests" / "regression" / "stage10_5_analyzer_golden_sets.json"
    rows = _EVAL.evaluate_golden_sets(golden_path, use_language_tool=False, hunspell_dict=None)
    by_key = {(r["profile"], r["analyzer"]): r for r in rows}

    # All 4 offline-capable required analyzers MUST achieve TP=1, FP=0, FN=0, TN=1 on BOTH profiles
    for profile in ("oblivion", "morrowind"):
        for analyzer in ("technical", "morphology", "terminology", "consistency"):
            row = by_key[(profile, analyzer)]
            assert row["TP"] == 1 and row["FN"] == 0, f"Expected recall hit for {profile}/{analyzer}: {row}"
            assert row["FP"] == 0 and row["TN"] == 1, f"Expected clean control for {profile}/{analyzer}: {row}"


def test_stage10_5_semantic_weak_heuristics_are_advisory_info_hints(tmp_path: Path) -> None:
    xml_path = tmp_path / "sem_hints.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>S1</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>I do not trust him. He will leave soon.</ORIGINAL>'
        '<TRADUIT>Я доверяю ему, и он скоро уйдет.</TRADUIT><STATUS>50</STATUS></ESP>'
        '<ESP><ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>S2</EDID><INDEX>2</INDEX>'
        '<ORIGINAL>He arrived yesterday.</ORIGINAL>'
        '<TRADUIT>Он не приходил вчера.</TRADUIT><STATUS>50</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8",
    )
    res = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"semantic"}, progress=False)
    by_rule = {i.rule_id: i for i in res.issues}
    for rule_id in ("negation_lost", "negation_added", "possible_omission"):
        assert rule_id in by_rule
        assert by_rule[rule_id].severity == Severity.INFO
        assert "подсказка" in by_rule[rule_id].message.casefold()
