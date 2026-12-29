from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.services import (
    SCHEMA_VERSION,
    EditingService,
    ProjectService,
    ServiceError,
)


_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<DocumentElement>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>TestGreeting</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Hello %PCName, welcome home.</ORIGINAL>'
    '<TRADUIT>Привет, добро пожаловать домой.</TRADUIT></ESP>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>TestFarewell</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>1</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Safe travels, friend.</ORIGINAL>'
    '<TRADUIT>Доброго пути, друг.</TRADUIT></ESP>\n'
    '  <ESP><GRUP>SCPT</GRUP><ID>00000003</ID><EDID>TestScript</EDID>'
    '<CHAMP>SCTX</CHAMP><INDEX>2</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>MessageBox "Привет"</ORIGINAL>'
    '<TRADUIT>MessageBox "Привет"</TRADUIT></ESP>\n'
    '</DocumentElement>\n'
)


def _write_sample(tmp_path: Path) -> Path:
    xml = tmp_path / "desk01_test.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    return xml


def test_project_service_lifecycle_and_review_state(tmp_path: Path) -> None:
    xml = _write_sample(tmp_path)
    proj = ProjectService(xml, profile_id="skyrim")
    state = proj.open_project(last_run_id="run_1")
    assert state.schema_version == SCHEMA_VERSION
    assert state.project_id.startswith("prj_")
    assert state.file_sha256

    saved = proj.save_review_state({"view_mode": "review", "rule_filter": "missing_format_token", "unknown_key": 123})
    assert saved["view_mode"] == "review"
    assert "unknown_key" not in saved

    resumed_state, review = proj.resume_project(last_run_id="run_1")
    assert resumed_state.project_id == state.project_id
    assert review["rule_filter"] == "missing_format_token"

    proj.close_project()
    assert proj.state is None


def test_editing_service_apply_undo_bulk_and_script_guard(tmp_path: Path) -> None:
    xml = _write_sample(tmp_path)
    editor = EditingService(xml, profile_id="skyrim")

    # Apply single edit to TestGreeting
    rec = editor.get_record("INFO:00000000:TestGreeting:NAM1:1") if False else None
    from mod_translation_qa.parsers.eet_parser import EetParser
    records = list(EetParser().iter_records(xml))
    greeting_id = records[0].record_id
    farewell_id = records[1].record_id
    script_id = records[2].record_id

    # Wrong expected_text raises structured conflict error
    with pytest.raises(ServiceError) as exc:
        editor.apply_single_edit(greeting_id, "Привет, %PCName!", expected_text="WRONG")
    assert exc.value.code == "conflict"

    res_a = editor.apply_single_edit(
        greeting_id,
        "Привет, %PCName, добро пожаловать домой.",
        expected_text=records[0].translation,
        recheck=False,
    )
    assert res_a["ok"] is True
    op_a = res_a["op_id"]

    # Independent edit on TestFarewell
    res_b = editor.apply_single_edit(
        farewell_id,
        "Удачной дороги, друг.",
        expected_text=records[1].translation,
        recheck=False,
    )
    assert res_b["ok"] is True

    # Undoing op_a must preserve edit on TestFarewell
    undo_res = editor.undo_operation(op_a)
    assert undo_res["ok"] is True
    after_undo = {r.record_id: r.translation for r in EetParser().iter_records(xml)}
    assert after_undo[greeting_id] == "Привет, добро пожаловать домой."
    assert after_undo[farewell_id] == "Удачной дороги, друг."

    # Safe bulk replace must skip protected SCPT:SCTX record
    preview = editor.preview_or_apply_bulk_replace("Привет", "Здравствуй", dry_run=True, scope="all")
    assert preview["matched_records"] == 1
    assert preview["skipped_protected"] == 1

    applied = editor.preview_or_apply_bulk_replace(
        "Привет",
        "Здравствуй",
        dry_run=False,
        scope="all",
        preview_sha256=preview["preview_sha256"],
        preview_id=preview["preview_id"],
    )
    assert applied["applied_records"] == 1
    after_bulk = {r.record_id: r.translation for r in EetParser().iter_records(xml)}
    assert "Здравствуй" in after_bulk[greeting_id]
    assert after_bulk[script_id] == 'MessageBox "Привет"'


def test_decision_suppression_parity_without_http(tmp_path: Path) -> None:
    xml = _write_sample(tmp_path)
    engine = QAEngine("skyrim")
    result = engine.check_file(xml, only_translated=False, progress=False)
    assert result.issues

    first = result.issues[0]
    editor = EditingService(xml, profile_id="skyrim")
    editor.record_decision(first.record_id, first.rule_id, scope="record", reason="accepted_test")

    kept, suppressed = EditingService.filter_suppressed_issues(xml, result.issues)
    assert suppressed == 1
    assert len(kept) == len(result.issues) - 1
