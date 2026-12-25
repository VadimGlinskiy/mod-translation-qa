from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.core.control_diff import compare_against_control_export
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.storage.decisions import DecisionStore, compare_qa_runs


def _write_xml(path: Path, rows: list[tuple[str, str, str, str, str]]) -> Path:
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for form_id, edid, orig, trad, status in rows:
        parts.append(
            f'<ESP><ID>{form_id}</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP>'
            f'<EDID>{edid}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(orig)}</ORIGINAL><TRADUIT>{escape(trad)}</TRADUIT><STATUS>{status}</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    path.write_text("\n".join(parts), encoding="utf-8-sig")
    return path


def test_x09_detects_deleted_record_mutated_original_and_status_99(tmp_path: Path) -> None:
    ctrl = _write_xml(
        tmp_path / "control.xml",
        [
            ("01000001", "E1", "Hello.", "", "0"),
            ("01000002", "E2", "Goodbye.", "", "0"),
            ("01000003", "E3", "Stay safe.", "", "0"),
        ],
    )
    trad = _write_xml(
        tmp_path / "translated.xml",
        [
            ("01000001", "E1", "Hello mutated!", "Привет.", "50"),
            # E2 deleted!
            ("01000003", "E3", "Stay safe.", "Береги себя.", "99"),
        ],
    )
    diff = compare_against_control_export(trad, ctrl)
    assert diff["clean"] is False
    assert len(diff["deleted_records"]) == 1
    assert diff["deleted_records"][0]["record_id"].endswith(":E2:NAM1:0")
    assert len(diff["original_changed"]) == 1
    assert len(diff["service_field_changed"]) == 1
    assert diff["service_field_changed"][0]["reason"] == "disallowed_status_99"


def test_x10_decisions_scoped_to_mod_and_unverified_when_analyzer_disabled(tmp_path: Path) -> None:
    store = DecisionStore(tmp_path / "decisions.json")
    store.record(
        mod_scope="ModA",
        record_uid="INFO|01000001|E1|NAM1|0",
        rule_id="space_before_punctuation",
        rule_version="1.0",
        translation_text="Привет !",
        verdict="false_positive",
        reason="Intentional stylization",
    )
    # Exact match hits
    hit = store.lookup(
        mod_scope="ModA",
        record_uid="INFO|01000001|E1|NAM1|0",
        rule_id="space_before_punctuation",
        rule_version="1.0",
        translation_text="Привет !",
    )
    assert hit is not None and hit.verdict == "false_positive"
    # Different mod, different rule version, or changed text MUST NOT inherit decision!
    assert store.lookup(mod_scope="ModB", record_uid="INFO|01000001|E1|NAM1|0", rule_id="space_before_punctuation", rule_version="1.0", translation_text="Привет !") is None
    assert store.lookup(mod_scope="ModA", record_uid="INFO|01000001|E1|NAM1|0", rule_id="space_before_punctuation", rule_version="2.0", translation_text="Привет !") is None
    assert store.lookup(mod_scope="ModA", record_uid="INFO|01000001|E1|NAM1|0", rule_id="space_before_punctuation", rule_version="1.0", translation_text="Привет!") is None

    # Compare runs: disabling technical analyzer marks previous technical finding as UNVERIFIED, NOT resolved!
    xml_bad = _write_xml(tmp_path / "run.xml", [("01000001", "E1", "Wait!", "Стой !", "50")])
    engine = QAEngine(profile="oblivion")
    r_prev = engine.check_project(xml_bad, analyzers={"technical"}, progress=False)
    r_no_tech = engine.check_project(xml_bad, analyzers={"semantic"}, progress=False)
    diff_unverified = compare_qa_runs(r_prev, r_no_tech)
    assert len(diff_unverified["resolved"]) == 0
    assert len(diff_unverified["unverified"]) == 1

    # Actually fixing the text with technical analyzer enabled marks it RESOLVED!
    xml_fixed = _write_xml(tmp_path / "run.xml", [("01000001", "E1", "Wait!", "Стой!", "50")])
    r_fixed = engine.check_project(xml_fixed, analyzers={"technical"}, progress=False)
    diff_resolved = compare_qa_runs(r_prev, r_fixed)
    assert len(diff_resolved["resolved"]) == 1
    assert len(diff_resolved["unverified"]) == 0
