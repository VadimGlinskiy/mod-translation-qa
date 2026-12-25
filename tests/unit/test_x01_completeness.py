from __future__ import annotations

from pathlib import Path

from mod_translation_qa.agent_api import summary_payload
from mod_translation_qa.analyzers.technical import classify_translation_presence
from mod_translation_qa.core.engine import QAEngine


def _write_x01_xml(path: Path) -> Path:
    xml = """<?xml version="1.0" standalone="yes"?>
<DocumentElement>
  <ESP>
    <ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>MissingTag</EDID><INDEX>0</INDEX>
    <ORIGINAL>Hello there.</ORIGINAL><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Empty50</EDID><INDEX>0</INDEX>
    <ORIGINAL>Hello friend.</ORIGINAL><TRADUIT></TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000003</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Space80</EDID><INDEX>0</INDEX>
    <ORIGINAL>Good day.</ORIGINAL><TRADUIT>   </TRADUIT><STATUS>80</STATUS>
  </ESP>
  <ESP>
    <ID>01000004</ID><GRUP>BOOK</GRUP><CHAMP>DESC</CHAMP><EDID>TagsOnly50</EDID><INDEX>0</INDEX>
    <ORIGINAL>&lt;FONT face="3"&gt;Chapter One&lt;/FONT&gt;</ORIGINAL>
    <TRADUIT>&lt;FONT face="3"&gt;  &lt;/FONT&gt;</TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000005</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>StatusZero</EDID><INDEX>0</INDEX>
    <ORIGINAL>Untranslated line.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS>
  </ESP>
  <ESP>
    <ID>01000006</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Status98</EDID><INDEX>0</INDEX>
    <ORIGINAL>Line 98.</ORIGINAL><TRADUIT></TRADUIT><STATUS>98</STATUS>
  </ESP>
  <ESP>
    <ID>01000007</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Status99</EDID><INDEX>0</INDEX>
    <ORIGINAL>Line 99.</ORIGINAL><TRADUIT></TRADUIT><STATUS>99</STATUS>
  </ESP>
  <ESP>
    <ID>01000008</ID><GRUP>INFO</GRUP><CHAMP>SCTX</CHAMP><EDID>ServiceScript</EDID><INDEX>0</INDEX>
    <ORIGINAL>SetStage MQ01 10</ORIGINAL><TRADUIT></TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000009</ID><GRUP>DIAL</GRUP><CHAMP>FULL</CHAMP><EDID>EmptyTopicOrig</EDID><INDEX>0</INDEX>
    <ORIGINAL></ORIGINAL><TRADUIT></TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>0100000A</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>NormalTranslated</EDID><INDEX>0</INDEX>
    <ORIGINAL>Safe travels.</ORIGINAL><TRADUIT>Доброго пути.</TRADUIT><STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    path.write_text(xml, encoding="utf-8-sig")
    return path


def test_x01_default_check_sees_empty_missing_tags_only_and_status_zero(tmp_path: Path) -> None:
    xml_path = _write_x01_xml(tmp_path / "x01_mod.xml")
    engine = QAEngine(profile="oblivion")
    # Default only_translated=True MUST still catch missing/empty/whitespace/tags-only/status-0!
    result = engine.check_project(xml_path, analyzers={"technical"}, only_translated=True, progress=False)

    by_edid = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, []).append(issue)

    assert any(i.rule_id == "missing_traduit_field" for i in by_edid.get("MissingTag", []))
    assert any(i.rule_id == "empty_translation" and i.context.get("presence") == "empty_tag" for i in by_edid.get("Empty50", []))
    assert any(i.rule_id == "empty_translation" and i.context.get("presence") == "whitespace_only" for i in by_edid.get("Space80", []))
    assert any(i.rule_id == "empty_translation" and i.context.get("presence") == "tags_only" for i in by_edid.get("TagsOnly50", []))
    assert any(i.rule_id == "untranslated_status_zero" for i in by_edid.get("StatusZero", []))
    assert any(i.rule_id == "empty_translation" for i in by_edid.get("Status98", []))
    assert any(i.rule_id == "empty_translation" for i in by_edid.get("Status99", []))

    # Service SCTX, empty-original topic, and normal translated line must NOT produce completeness errors
    assert "ServiceScript" not in by_edid
    assert "EmptyTopicOrig" not in by_edid
    assert "NormalTranslated" not in by_edid


def test_x01_agent_summary_sees_empty_translation_at_status_50_by_default(tmp_path: Path) -> None:
    xml_path = _write_x01_xml(tmp_path / "x01_agent.xml")
    engine = QAEngine(profile="oblivion")
    result = engine.check_project(xml_path, analyzers={"technical"}, progress=False)
    summary = summary_payload(result)
    rule_ids = {item["rule_id"] for item in summary["issues"]}
    assert "missing_traduit_field" in rule_ids
    assert "empty_translation" in rule_ids
    assert "untranslated_status_zero" in rule_ids


def test_x01_empty_and_tags_only_not_sent_to_language_analyzers(tmp_path: Path) -> None:
    xml_path = _write_x01_xml(tmp_path / "x01_lang.xml")
    engine = QAEngine(profile="oblivion")
    result = engine.check_project(xml_path, analyzers={"technical", "spelling", "style"}, only_translated=True, progress=False)
    # Only NormalTranslated should be checked by language analyzers; no spelling/style issues on Empty50/TagsOnly50
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        if edid in {"MissingTag", "Empty50", "Space80", "TagsOnly50", "StatusZero"}:
            assert issue.analyzer == "technical"
