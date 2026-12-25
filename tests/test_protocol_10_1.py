from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "freeze_protocol_10_1.py"
_SPEC = importlib.util.spec_from_file_location("freeze_protocol_10_1", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


def test_assign_defect_ids_groups_same_record_and_span() -> None:
    issues = [
        {"record_id": "INFO:1:T:NAM1:0", "rule_id": "a", "fragment_start": 5, "fragment_end": 12},
        {"record_id": "INFO:1:T:NAM1:0", "rule_id": "b", "fragment_start": 5, "fragment_end": 12},
        {"record_id": "INFO:1:T:NAM1:0", "rule_id": "c", "fragment_start": 20, "fragment_end": 25},
    ]
    enriched, unique_count = _MOD.assign_defect_ids(issues)
    assert unique_count == 2
    assert enriched[0]["defect_id"] == enriched[1]["defect_id"]
    assert enriched[2]["defect_id"] != enriched[0]["defect_id"]


def test_stratified_sample_is_deterministic_and_preserves_empty_fields(tmp_path: Path) -> None:
    xml_file = tmp_path / "sample.xml"
    xml_file.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DocumentElement>"
        "<ESP><ID>1</ID><GRUP>WEAP</GRUP><CHAMP>FULL</CHAMP><EDID>W1</EDID><INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Sword</ORIGINAL><TRADUIT>Меч</TRADUIT></ESP>"
        "<ESP><ID>2</ID><GRUP>WEAP</GRUP><CHAMP>FULL</CHAMP><EDID>W2</EDID><INDEX>0</INDEX><STATUS>0</STATUS><ORIGINAL>Axe</ORIGINAL><TRADUIT></TRADUIT></ESP>"
        "<ESP><ID>3</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>D1</EDID><INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Hi</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>"
        "</DocumentElement>",
        encoding="utf-8",
    )
    raw = _MOD.parse_raw_xml_records(xml_file)
    assert len(raw) == 3
    assert raw[1]["translation"] == ""
    s1, meta1 = _MOD.build_stratified_sample(raw, flagged_record_ids=set(), seed="s1", target_size=2)
    s2, meta2 = _MOD.build_stratified_sample(raw, flagged_record_ids=set(), seed="s1", target_size=2)
    assert s1 == s2
    assert meta1 == meta2
    assert len(s1) == 2
    assert set(meta1.keys()) == {"WEAP.FULL", "INFO.NAM1"}
