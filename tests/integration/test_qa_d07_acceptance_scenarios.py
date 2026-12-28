"""Formal QA-D07 automated verification of all 4 user scenarios (1.0 acceptance)."""
from __future__ import annotations

import json
from pathlib import Path

from mod_translation_qa.autofix.patch_export import export_versioned_patch
from mod_translation_qa.autofix.rollback import rollback_run
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import AutofixLevel, FixProposal, sha256_bytes
from mod_translation_qa.core.run_diff import compare_run_results
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def _sample_xml(translation: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<DocumentElement><ESP><GRUP>MISC</GRUP><ID>00001001</ID><EDID>AcceptItem</EDID>"
        "<CHAMP>FULL</CHAMP><INDEX>1</INDEX><STATUS>1</STATUS>"
        "<ORIGINAL>Iron Dagger!</ORIGINAL>"
        f"<TRADUIT>{translation}</TRADUIT>"
        "</ESP></DocumentElement>\n"
    ).encode("utf-8")


def test_qa_d07_all_four_user_scenarios(tmp_path: Path) -> None:
    cfg = QaConfig(language_tool=False)
    engine = QAEngine(profile="fallout4", config=cfg)

    # Scenario 1: Check standalone finished translation
    xml_path = tmp_path / "MyMod_ru.xml"
    orig_bytes = _sample_xml("Железный кинжал !")
    xml_path.write_bytes(orig_bytes)
    run_1 = engine.check_project(xml_path, progress=False)
    assert run_1.summary.records_checked == 1
    assert any(i.rule_id == "space_before_punctuation" for i in run_1.issues)

    # Scenario 2: Fix safely + recheck + verify rollback capability
    rec = next(EetParser().open(xml_path).iter_records())
    pos = rec.translation.index(" !")
    edit = TextEdit(
        record_ordinal=rec.ordinal,
        record_id=rec.record_id,
        fragment_start=pos,
        fragment_end=pos + 2,
        before_fragment=" !",
        after_fragment="!",
        before_text=rec.translation,
        after_text=rec.translation[:pos] + "!" + rec.translation[pos + 2 :],
        rule_id="space_before_punctuation",
        level="safe",
    )
    journal_dir = tmp_path / "qa_work" / "journal"
    backup_dir = tmp_path / "qa_work" / "backups"
    EetWriter().apply(
        xml_path,
        [edit],
        expected_file_sha256=sha256_bytes(orig_bytes),
        backup_dir=backup_dir,
        journal_dir=journal_dir,
        run_id="d07-run",
        metadata={"mode": "safe", "profile": "fallout4"},
    )
    run_2 = engine.check_project(xml_path, progress=False)
    assert not any(i.rule_id == "space_before_punctuation" for i in run_2.issues)

    # Scenario 3: Versioned patch export (schema_version=2) for Translation Core
    prop = FixProposal(
        issue_id="i1",
        record_ordinal=rec.ordinal,
        record_id=rec.record_id,
        analyzer="technical",
        rule_id="space_before_punctuation",
        level=AutofixLevel.SAFE,
        confidence=1.0,
        fragment_start=pos,
        fragment_end=pos + 2,
        before_fragment=" !",
        after_fragment="!",
        before_text=rec.translation,
        after_text=edit.after_text,
    )
    patch_path, payload = export_versioned_patch(
        proposals=[prop],
        output_path=tmp_path / "qa_out" / "patch_v2.json",
        project_id="proj_d07",
        qa_run_id=run_1.run_id,
    )
    assert patch_path.is_file()
    assert payload["schema_version"] == "2"
    written = json.loads(patch_path.read_text(encoding="utf-8"))
    assert len(written["corrections"]) == 1
    assert written["corrections"][0]["expected_translation_sha256"]

    # Scenario 4: Compare previous vs current run (resolved/remaining/new)
    diff = compare_run_results(run_1, run_2)
    assert diff["counts"]["resolved"] >= 1
    assert diff["counts"]["new"] == 0

    # Rollback restores exact original bytes
    rb = rollback_run("d07-run", journal_dir)
    assert rb["restored"] is True
    assert xml_path.read_bytes() == orig_bytes
