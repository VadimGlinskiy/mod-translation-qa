from __future__ import annotations

import json
import hashlib

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.integrations.eet import (
    EetTranslatorIntegration,
    load_work_translations,
    translator_integration_for_profile,
)
from mod_translation_qa.parsers.eet_parser import EetParser


def _xml() -> bytes:
    return b'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>one</EDID><CHAMP>NAM1</CHAMP>
    <ORIGINAL>Welcome %PCName%.</ORIGINAL><TRADUIT/><INDEX>-1</INDEX><STATUS>0</STATUS>
  </ESP>
  <ESP><GRUP>INFO</GRUP><ID>0002</ID><EDID>two</EDID><CHAMP>NAM1</CHAMP>
    <ORIGINAL>Welcome %PCName%.</ORIGINAL><TRADUIT/><INDEX>-1</INDEX><STATUS>0</STATUS>
  </ESP>
</DocumentElement>
'''


def test_work_folder_applies_out_json_and_duplicate_map_for_check(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    (work / "orig_backup.xml").write_bytes(_xml())
    (work / "out" / "chunk.json").write_text(json.dumps({"0": "Добро пожаловать."}), encoding="utf-8")
    (work / "dups.json").write_text(json.dumps({"1": "0"}), encoding="utf-8")

    merged = load_work_translations(work)
    result = QAEngine("morrowind", QaConfig(language_tool=False)).check_project(
        work,
        analyzers={"technical"},
        progress=False,
    )

    assert merged == {0: "Добро пожаловать.", 1: "Добро пожаловать."}
    assert result.options["translator_work_dir"] == str(work.resolve())
    assert result.options["translator_source"] == "pending_out_json"
    assert result.options["translator_integration"] == "morrowind-mod-translator"
    assert {issue.record_ordinal for issue in result.issues if issue.rule_id == "placeholder_mismatch"} == {0, 1}
    assert all(issue.translated_text == "Добро пожаловать." for issue in result.issues)


def test_oblivion_work_folder_uses_its_own_adapter(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    (work / "orig_backup.xml").write_bytes(_xml())

    result = QAEngine("oblivion", QaConfig(language_tool=False)).check_project(
        work,
        analyzers={"technical"},
        progress=False,
    )

    assert result.options["translator_integration"] == "oblivion-mod-translator"


def test_unknown_profile_does_not_fall_back_to_morrowind_adapter() -> None:
    import pytest

    from mod_translation_qa.integrations.base import IntegrationError

    with pytest.raises(IntegrationError, match="No translator work-folder adapter"):
        translator_integration_for_profile("unconfigured-game")


def test_all_game_profiles_have_a_shared_eet_work_adapter() -> None:
    from mod_translation_qa.profiles.loader import load_profile

    expected_names = {
        "morrowind": "morrowind-mod-translator",
        "oblivion": "oblivion-mod-translator",
        "skyrim": "skyrim-mod-translator",
        "fallout3": "fallout3-mod-translator",
        "vegas": "vegas-mod-translator",
        "fallout4": "fallout4-mod-translator",
    }

    for profile_id, integration_name in expected_names.items():
        profile = load_profile(profile_id)
        adapter = translator_integration_for_profile(profile.meta.id)
        assert adapter.name == integration_name
        assert profile.rules.charset
        if profile_id in {"skyrim", "fallout3", "vegas", "fallout4"}:
            assert profile.rules.player_address_fields == []


def test_adapter_materializes_pending_outputs_without_touching_work_xml(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    backup = work / "orig_backup.xml"
    original = _xml()
    backup.write_bytes(original)
    (work / "out" / "chunk.json").write_text(json.dumps({"0": "Готово."}), encoding="utf-8")

    effective, source_kind, context_xml = EetTranslatorIntegration().materialize_work_xml(
        work,
        tmp_path / "effective.xml",
    )

    assert source_kind == "pending_out_json"
    assert context_xml == backup
    assert backup.read_bytes() == original
    assert effective != backup


def test_pending_work_uses_manifest_xml_as_context_when_available(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    backup = work / "orig_backup.xml"
    original = _xml()
    backup.write_bytes(original)
    final = tmp_path / "ExampleMod.xml"
    final.write_bytes(original)
    (work / "manifest.json").write_text(json.dumps({"mod_xml": str(final)}), encoding="utf-8")

    _, source_kind, context_xml = EetTranslatorIntegration().materialize_work_xml(
        work,
        tmp_path / "effective.xml",
    )

    assert source_kind == "pending_out_json"
    assert context_xml == final


def test_adapter_uses_final_xml_only_when_manifest_hash_matches(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    backup = work / "orig_backup.xml"
    backup_bytes = _xml()
    backup.write_bytes(backup_bytes)
    final = tmp_path / "final.xml"
    final_bytes = _xml().replace(b"<TRADUIT/>", b"<TRADUIT>Final %PCName%</TRADUIT>")
    final.write_bytes(final_bytes)
    manifest = {
        "schema_version": 1,
        "mod_xml": str(final),
        "source_xml_sha256": hashlib.sha256(backup_bytes).hexdigest(),
        "applied_xml_sha256": hashlib.sha256(final_bytes).hexdigest(),
    }
    (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (work / "out" / "chunk.json").write_text(json.dumps({"0": "Pending"}), encoding="utf-8")
    adapter = EetTranslatorIntegration()

    selected, source_kind, _ = adapter.materialize_work_xml(work, tmp_path / "selected.xml")

    assert selected == final
    assert source_kind == "verified_final_xml"

    final.write_bytes(_xml())
    selected, source_kind, _ = adapter.materialize_work_xml(work, tmp_path / "fallback.xml")

    assert source_kind == "pending_out_json"
    assert selected != final
    assert next(EetParser().open(selected).iter_records()).translation == "Pending"


def test_work_check_imports_only_nonduplicate_current_audit_findings(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    backup_bytes = b'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><ESP><GRUP>DIAL</GRUP><ID>0001</ID><EDID>Greeting</EDID>
<CHAMP>FULL</CHAMP><ORIGINAL>Hello.</ORIGINAL><TRADUIT></TRADUIT>
<INDEX>-1</INDEX><STATUS>0</STATUS></ESP></DocumentElement>
'''
    (work / "orig_backup.xml").write_bytes(backup_bytes)
    out_path = work / "out" / "dial.json"
    out_path.write_text(json.dumps({"0": "Вы пришли !"}, ensure_ascii=False), encoding="utf-8")
    digest = hashlib.sha256()
    digest.update(out_path.name.encode("utf-8"))
    digest.update(b"\0")
    digest.update(out_path.read_bytes())
    digest.update(b"\0")
    audit = {
        "schema_version": "1.0",
        "producer": "oblivion-mod-translator",
        "mod_xml": "mod.xml",
        "source_xml_sha256": hashlib.sha256(backup_bytes).hexdigest(),
        "outputs_sha256": digest.hexdigest(),
        "summary": {"blocking_count": 1, "warning_count": 1},
        "issues": [
            {
                "record_index": 0,
                "record_id": "DIAL:0001:Greeting:FULL:-1",
                "rule_id": "space_before_punctuation",
                "severity": "error",
                "message": "Перед ! или ? стоит пробел.",
                "original": "Hello.",
                "translation": "Вы пришли !",
                "details": {},
            },
            {
                "record_index": 0,
                "record_id": "DIAL:0001:Greeting:FULL:-1",
                "rule_id": "dialogue_vy",
                "severity": "warning",
                "message": "Проверьте обращение.",
                "original": "Hello.",
                "translation": "Вы пришли !",
                "details": {},
            },
        ],
    }
    (work / "audit_report.json").write_text(json.dumps(audit, ensure_ascii=False), encoding="utf-8")

    result = QAEngine("oblivion", QaConfig(language_tool=False)).check_project(
        work,
        analyzers={"technical"},
        progress=False,
    )

    imported = [issue for issue in result.issues if issue.analyzer == "translator_audit"]
    assert result.options["translator_audit_imported"] == 1
    assert result.options["translator_audit_duplicates_skipped"] == 1
    assert [(issue.rule_id, issue.source) for issue in imported] == [("dialogue_vy", "audit_report.json")]
    assert any(issue.rule_id == "space_before_punctuation" for issue in result.issues)


def test_work_check_skips_stale_audit_report(tmp_path) -> None:
    work = tmp_path / "work" / "ExampleMod"
    (work / "out").mkdir(parents=True)
    backup_bytes = _xml()
    (work / "orig_backup.xml").write_bytes(backup_bytes)
    out_path = work / "out" / "chunk.json"
    out_path.write_text(json.dumps({"0": "Добро пожаловать."}), encoding="utf-8")
    (work / "audit_report.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "producer": "oblivion-mod-translator",
                "source_xml_sha256": hashlib.sha256(backup_bytes).hexdigest(),
                "outputs_sha256": "0" * 64,
                "summary": {},
                "issues": [],
            }
        ),
        encoding="utf-8",
    )

    result = QAEngine("oblivion", QaConfig(language_tool=False)).check_project(
        work,
        analyzers={"technical"},
        progress=False,
    )

    assert result.options["translator_audit_imported"] == 0
    assert any("Skipped stale audit_report.json" in warning for warning in result.context_warnings)
