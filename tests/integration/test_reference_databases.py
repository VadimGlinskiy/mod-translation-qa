from __future__ import annotations

import sqlite3
from pathlib import Path

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import Severity


def _write_xml(path: Path, translation: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>BOOK</GRUP>
    <ID>0001</ID>
    <EDID>qa_ancient_gate</EDID>
    <CHAMP>TEXT</CHAMP>
    <ORIGINAL>Ancient gate entrance</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
""",
        encoding="utf-8",
        newline="",
    )


def test_bdd_pair_is_a_nonblocking_hint_and_matching_pair_is_accepted(tmp_path: Path) -> None:
    project = tmp_path / "translator"
    xml_path = project / "work" / "mod.xml"
    bdd_path = project / "data" / "bdd.sqlite"
    bdd_path.parent.mkdir(parents=True)
    with sqlite3.connect(bdd_path) as connection:
        connection.execute(
            """CREATE TABLE bdd (
                grup TEXT, champ TEXT, edid TEXT, orig TEXT,
                orig_norm TEXT, orig_lower TEXT, trad TEXT
            )"""
        )
        connection.execute(
            "INSERT INTO bdd VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "BOOK",
                "TEXT",
                "qa_ancient_gate",
                "Ancient gate entrance",
                "Ancient gate entrance",
                "ancient gate entrance",
                "Вход к древним вратам",
            ),
        )

    _write_xml(xml_path, "Вход к древним вратам")
    accepted = QAEngine("morrowind").check_file(
        xml_path,
        analyzers={"terminology"},
        progress=False,
    )
    assert not [issue for issue in accepted.issues if issue.rule_id == "bdd_translation_hint"]

    _write_xml(xml_path, "Вход к старым воротам")
    suggested = QAEngine("morrowind").check_file(
        xml_path,
        analyzers={"terminology"},
        progress=False,
    )
    issue = next(issue for issue in suggested.issues if issue.rule_id == "bdd_translation_hint")
    assert issue.severity == Severity.INFO
    assert issue.suggestion == "Вход к древним вратам"
    assert issue.context["confirmed_pair"] is True
    assert issue.context["reference_source"] == "bdd"
    assert any(file.kind == "bdd_database" for file in suggested.context_files)
