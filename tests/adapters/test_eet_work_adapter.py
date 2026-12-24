from __future__ import annotations

import json

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.integrations.eet import EetTranslatorIntegration, load_work_translations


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
    assert {issue.record_ordinal for issue in result.issues if issue.rule_id == "placeholder_mismatch"} == {0, 1}
    assert all(issue.translated_text == "Добро пожаловать." for issue in result.issues)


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
