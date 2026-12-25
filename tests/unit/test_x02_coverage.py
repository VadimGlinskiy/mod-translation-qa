from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.agent_api import summary_payload
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.exceptions import EetParseError
from mod_translation_qa.core.models import QaStatus


def _write_clean_xml(path: Path) -> Path:
    xml = """<?xml version="1.0" standalone="yes"?>
<DocumentElement>
  <ESP>
    <ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Line1</EDID><INDEX>0</INDEX>
    <ORIGINAL>Hello friend.</ORIGINAL><TRADUIT>Привет, друг.</TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>Line2</EDID><INDEX>0</INDEX>
    <ORIGINAL>Safe travels.</ORIGINAL><TRADUIT>Доброго пути.</TRADUIT><STATUS>50</STATUS>
  </ESP>
  <ESP>
    <ID>01000003</ID><GRUP>INFO</GRUP><CHAMP>SCTX</CHAMP><EDID>Script1</EDID><INDEX>0</INDEX>
    <ORIGINAL>SetStage MQ01 10</ORIGINAL><TRADUIT></TRADUIT><STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    path.write_text(xml, encoding="utf-8-sig")
    return path


def test_x02_foreign_xml_and_empty_document_never_pass(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.xml"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(EetParseError):
        QAEngine(profile="oblivion").check_project(empty_file, analyzers={"technical"}, progress=False)

    foreign_path = tmp_path / "foreign.xml"
    foreign_path.write_text('<?xml version="1.0"?><OtherRoot><Item>Hello</Item></OtherRoot>', encoding="utf-8")
    with pytest.raises(EetParseError):
        QAEngine(profile="oblivion").check_project(foreign_path, analyzers={"technical"}, progress=False)

    empty_doc = tmp_path / "empty_eet.xml"
    empty_doc.write_text('<?xml version="1.0" standalone="yes"?><DocumentElement></DocumentElement>', encoding="utf-8")
    with pytest.raises(EetParseError):
        QAEngine(profile="oblivion").check_project(empty_doc, analyzers={"technical"}, progress=False)


def test_x02_status_filter_zero_records_explains_reason_and_not_passed(tmp_path: Path) -> None:
    xml_path = _write_clean_xml(tmp_path / "filtered.xml")
    result = QAEngine(profile="oblivion").check_project(
        xml_path, analyzers={"technical"}, statuses={"99"}, progress=False
    )
    assert result.status != QaStatus.PASSED
    assert result.coverage["scope"] == "empty"
    assert result.coverage["complete_check"] is False
    assert result.coverage["files"][0]["zero_coverage_reason"] == "filtered_by_status"
    fc = result.coverage["files"][0]
    assert (
        fc["translatable_with_text"]
        + fc["translatable_without_text"]
        + fc["excluded_by_rule"]
        + fc["unknown_purpose"]
        == fc["records_seen"]
    )


def test_x02_limit_truncation_marks_partial_and_never_full_pass(tmp_path: Path) -> None:
    xml_path = _write_clean_xml(tmp_path / "limited.xml")
    result = QAEngine(profile="oblivion").check_project(
        xml_path, analyzers={"technical"}, limit=1, progress=False
    )
    assert result.status != QaStatus.PASSED
    assert result.coverage["scope"] == "partial"
    assert result.coverage["complete_check"] is False
    assert result.coverage["files"][0]["truncated_by_limit"] is True


def test_x02_full_clean_run_is_complete_and_propagates_to_agent_summary(tmp_path: Path) -> None:
    xml_path = _write_clean_xml(tmp_path / "clean.xml")
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"technical"}, progress=False)
    assert result.status == QaStatus.PASSED
    assert result.coverage["complete_check"] is True
    assert result.coverage["scope"] == "full"
    fc = result.coverage["files"][0]
    assert fc["records_seen"] == 3
    assert fc["translatable_with_text"] == 2
    assert fc["excluded_by_rule"] == 1
    assert fc["translatable_with_text"] + fc["translatable_without_text"] + fc["excluded_by_rule"] + fc["unknown_purpose"] == 3
    summary = summary_payload(result)
    assert summary["coverage"]["complete_check"] is True
    assert summary["coverage"]["analyzers"]["technical"]["records_checked"] >= 2
